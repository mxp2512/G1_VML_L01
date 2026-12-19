from __future__ import annotations

import os
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from communication import MQTTClient
from sensors import AdaptiveSensorSuite
from simulation import (
    Farm,
    ZoneSpec,
    generate_default_zones,
    get_crop_profile,
    get_soil_props,
    load_map_from_csv,
    load_scenario,
)

from .farm_db import DEFAULT_RETENTION_DAYS, FarmDB
from .postgres_db import (
    PostgresFarmDB,
    PostgresSystemDB,
    create_postgres_pool,
    redact_database_url,
)
from .redis_coord import RedisCoordinator
from .system_db import SystemDB, validate_farm_id

ROOT_DIR = Path(__file__).resolve().parents[2]

ZONE_SCOPED_ACTIONS = frozenset(
    {
        "irrigate",
        "stop_irrigation",
        "fertilize",
        "fertilize_preset",
        "adjust_ph",
        "amend_ph",
        "flush_salinity",
        "drain_excess_water",
        "apply_fungicide",
        "set_shade",
        "set_rain_cover",
        "set_mulch",
        "set_windbreak",
        "set_misting",
        "set_ventilation",
        "set_grow_light",
        "set_heater",
        "set_co2",
        "set_auto_control",
    }
)

ADMIN_ONLY_ACTIONS = frozenset(
    {
        "set_scenario",
        "refill_reservoir",
        "set_sampling_policy",
    }
)

AUTO_PRUNE_INTERVAL_SEC = 3600.0
LEGACY_HARDCODED_START_DATE = date(2026, 10, 31)


class _CombinedFarmLock:
    """Context manager combining process-local threading.Lock with optional Redis distributed lock."""

    def __init__(
        self,
        local_lock: threading.Lock,
        redis_coord: Optional[RedisCoordinator],
        farm_id: str,
    ) -> None:
        self._local_lock = local_lock
        self._redis_coord = redis_coord
        self._farm_id = farm_id
        self._redis_cm: Any = None

    def __enter__(self) -> "_CombinedFarmLock":
        self._local_lock.acquire()
        if self._redis_coord is not None and self._redis_coord.enabled:
            self._redis_cm = self._redis_coord.farm_lock(self._farm_id)
            try:
                self._redis_cm.__enter__()
            except Exception:
                self._redis_cm = None
                self._local_lock.release()
                raise
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        try:
            if self._redis_cm is not None:
                self._redis_cm.__exit__(exc_type, exc, tb)
                self._redis_cm = None
        finally:
            self._local_lock.release()


class FarmManager:
    """Thread-safe coordinator for multi-user auth, RBAC, SQLite/PostgreSQL sync, Redis locking, and 30-day retention."""

    def __init__(
        self,
        data_dir: Path | str,
        enable_mqtt: bool = True,
        database_url: Optional[str] = None,
        redis_url: Optional[str] = None,
    ) -> None:
        self.data_dir = Path(data_dir)
        self.farms_dir = self.data_dir / "farms"
        self.farms_dir.mkdir(parents=True, exist_ok=True)

        db_url = (
            os.getenv("DATABASE_URL", "").strip()
            if database_url is None
            else str(database_url).strip()
        )
        r_url = (
            os.getenv("REDIS_URL", "").strip()
            if redis_url is None
            else str(redis_url).strip()
        )

        self._pg_pool: Any = None
        self._redacted_dsn: str = ""
        if db_url.startswith(("postgres://", "postgresql://")):
            self._pg_pool = create_postgres_pool(db_url)
            self._redacted_dsn = redact_database_url(db_url)
            self.system_db: Any = PostgresSystemDB(self._pg_pool)
            self.backend_mode = "postgresql"
        else:
            self.system_db = SystemDB(self.data_dir / "system.db")
            self.backend_mode = "sqlite"

        self.redis: Optional[RedisCoordinator] = RedisCoordinator(r_url) if r_url else None
        self.redis_enabled = bool(self.redis is not None and self.redis.enabled)

        self._locks_guard = threading.Lock()
        self._farm_locks: Dict[str, threading.Lock] = {}
        self._last_prune_ts: Dict[str, float] = {}
        self._last_autorun_ts: Dict[str, float] = {}

        self.enable_mqtt = enable_mqtt
        self.mqtt: Optional[MQTTClient] = None
        if enable_mqtt:
            try:
                client = MQTTClient()
                client.connect()
                self.mqtt = client
            except Exception:
                self.mqtt = None

    def close(self) -> None:
        """Close optional pooled PostgreSQL, Redis, and MQTT connections cleanly."""
        if self.redis is not None:
            self.redis.close()
            self.redis_enabled = False
        if self._pg_pool is not None:
            try:
                self._pg_pool.close()
            except Exception:
                pass
            self._pg_pool = None
        if self.mqtt is not None:
            try:
                self.mqtt.disconnect()
            except Exception:
                pass
            self.mqtt = None

    def _get_farm_lock(self, farm_id: str) -> _CombinedFarmLock:
        fid = validate_farm_id(farm_id)
        with self._locks_guard:
            if fid not in self._farm_locks:
                self._farm_locks[fid] = threading.Lock()
            local_lock = self._farm_locks[fid]
        return _CombinedFarmLock(local_lock, self.redis if self.redis_enabled else None, fid)

    def get_farm_db(self, farm_id: str) -> Any:
        fid = validate_farm_id(farm_id)
        if self.backend_mode == "postgresql":
            return PostgresFarmDB(self._pg_pool, fid, self._redacted_dsn)
        return FarmDB(self.farms_dir / f"{fid}.db")

    def _save_state_locked(
        self,
        farm_id: str,
        farm_db: Any,
        farm: Farm,
        updated_by: str,
    ) -> int:
        new_version = farm_db.save_state(farm.to_state_dict(), updated_by=updated_by)
        if self.redis is not None and self.redis.enabled:
            meta = farm_db.get_state_meta()
            self.redis.set_sync_meta(farm_id, meta)
        return new_version

    # ── Account & Farm Registry ──────────────────────────────────────────────

    def has_any_user(self) -> bool:
        return self.system_db.has_any_user()

    def register_user(self, username: str, password: str) -> dict:
        return self.system_db.register_user(username, password)

    def authenticate_user(self, username: str, password: str) -> Optional[dict]:
        return self.system_db.authenticate_user(username, password)

    def get_user_by_id(self, user_id: int) -> Optional[dict]:
        return self.system_db.get_user_by_id(user_id)

    def list_user_farms(self, user_id: int) -> List[dict]:
        return self.system_db.list_user_farms(user_id)

    def _default_specs(self) -> List[ZoneSpec]:
        default_map = ROOT_DIR / "config" / "maps" / "default_farm_map.csv"
        return load_map_from_csv(default_map) if default_map.exists() else generate_default_zones()

    def _init_farm_instance(
        self,
        scenario_id: str = "normal",
        specs: Optional[List[ZoneSpec]] = None,
        start_time: Optional[datetime] = None,
    ) -> Farm:
        scen = load_scenario(scenario_id, ROOT_DIR / "config" / "scenarios")
        zone_specs = specs if specs is not None else self._default_specs()
        return Farm(scenario=scen, zone_specs=zone_specs, seed=42, start_time=start_time)

    def _publish_telemetry_if_needed(self, farm: Farm, snap: dict) -> None:
        if self.mqtt is None or not snap.get("sensor_sampled_this_tick", False):
            return
        try:
            suite = AdaptiveSensorSuite(list(farm.zones.keys()), seed=farm.seed)
            payload = suite.sample_farm(snap, force=True)
            if payload is not None:
                self.mqtt.publish("telemetry", payload)
        except Exception:
            pass

    def _advance_and_record_ticks(
        self,
        farm: Farm,
        farm_db: FarmDB,
        steps: int = 1,
        dt_minutes: int = 10,
        publish_last_mqtt: bool = True,
    ) -> dict:
        ticks: List[Tuple[dict, List[dict]]] = []
        last_snap: dict = {}
        n_steps = max(1, min(int(steps), 4320))
        for _ in range(n_steps):
            last_snap = farm.step(dt_minutes=dt_minutes)
            agg = farm.aggregate_metrics()
            zones_flat = [z.flat_summary() for z in farm.zones.values()]
            ticks.append((agg, zones_flat))
        farm_db.append_ticks(ticks)
        if publish_last_mqtt and last_snap:
            self._publish_telemetry_if_needed(farm, last_snap)
        return last_snap

    def _maybe_auto_prune(self, farm_id: str, farm_db: FarmDB) -> Optional[dict]:
        now_monotonic = time.monotonic()
        last = self._last_prune_ts.get(farm_id, 0.0)
        if now_monotonic - last < AUTO_PRUNE_INTERVAL_SEC:
            return None
        self._last_prune_ts[farm_id] = now_monotonic
        return farm_db.prune_expired_logs(retention_days=DEFAULT_RETENTION_DAYS, compact=False)

    def _load_or_init_farm_locked(
        self,
        farm_db: Any,
        actor_username: str,
        start_time: Optional[datetime] = None,
        farm_id: Optional[str] = None,
    ) -> Tuple[int, Farm, dict]:
        version, state_dict, meta = farm_db.load_state()
        if state_dict is not None:
            return version, Farm.from_state_dict(state_dict), meta
        target_now = (start_time or datetime.now()).replace(tzinfo=None)
        init_start = target_now - timedelta(minutes=18 * 10)
        farm = self._init_farm_instance(start_time=init_start)
        self._advance_and_record_ticks(farm, farm_db, steps=18, dt_minutes=10, publish_last_mqtt=False)
        if farm_id:
            version = self._save_state_locked(farm_id, farm_db, farm, actor_username)
        else:
            version = farm_db.save_state(farm.to_state_dict(), updated_by=actor_username)
        meta = farm_db.get_state_meta()
        return version, farm, meta

    def create_farm_for_user(
        self,
        user_id: int,
        name: str,
        scenario_id: str = "normal",
        specs: Optional[List[ZoneSpec]] = None,
        warmup_ticks: int = 18,
        start_time: Optional[datetime] = None,
    ) -> dict:
        """Create a new farm DB owned by user_id, returning farm metadata & initial state."""
        user = self.system_db.get_user_by_id(user_id)
        if user is None:
            raise LookupError("User account not found.")

        created = self.system_db.create_farm(admin_user_id=user_id, name=name)
        fid = created["farm_id"]
        farm_db = self.get_farm_db(fid)
        lock = self._get_farm_lock(fid)
        with lock:
            target_now = (start_time or datetime.now()).replace(tzinfo=None)
            init_start = (
                target_now - timedelta(minutes=warmup_ticks * 10)
                if warmup_ticks > 0
                else target_now
            )
            farm = self._init_farm_instance(
                scenario_id=scenario_id, specs=specs, start_time=init_start
            )
            if warmup_ticks > 0:
                self._advance_and_record_ticks(
                    farm, farm_db, steps=warmup_ticks, dt_minutes=10, publish_last_mqtt=False
                )
            version = self._save_state_locked(fid, farm_db, farm, user["username"])
            farm_db.add_command_log(
                "create_farm",
                "ALL",
                {"name": created["name"], "scenario_id": scenario_id},
                actor_username=user["username"],
                timestamp=farm.current_timestamp_iso(),
            )
        perm = self.system_db.check_access(user_id, fid)
        return {
            "farm_id": fid,
            "name": created["name"],
            "version": version,
            "farm": farm,
            "permission": perm,
        }

    def open_farm_by_id(
        self,
        user_id: int,
        farm_id: str,
        history_limit: int = 288,
        client_now: Optional[datetime] = None,
    ) -> dict:
        """Load synced farm state & RBAC-scoped telemetry/command history for user_id."""
        perm = self.system_db.check_access(user_id, farm_id)
        fid = perm["farm_id"]
        user = self.system_db.get_user_by_id(user_id)
        uname = user["username"] if user else f"user-{user_id}"

        farm_db = self.get_farm_db(fid)
        lock = self._get_farm_lock(fid)
        with lock:
            self._maybe_auto_prune(fid, farm_db)
            version, farm, meta = self._load_or_init_farm_locked(
                farm_db, uname, start_time=client_now
            )
            if client_now is not None and farm.sim_start_time.date() == LEGACY_HARDCODED_START_DATE:
                old_dt = farm.current_datetime()
                delta_min = farm.rebase_clock_to(client_now)
                farm_db.rebase_telemetry_timestamps(
                    old_dt,
                    farm.current_datetime(),
                    sim_minute_delta=delta_min,
                )
                version = self._save_state_locked(fid, farm_db, farm, uname)
                meta = farm_db.get_state_meta()
            all_zone_ids = list(farm.zones.keys())
            visible_zones = (
                all_zone_ids
                if perm["is_admin"]
                else [z for z in perm["allowed_zones"] if z in farm.zones]
            )
            history = (
                farm_db.get_farm_history(limit=history_limit)
                if perm["is_admin"]
                else farm_db.get_zones_history(visible_zones, limit=history_limit)
            )
            recent_commands = farm_db.get_recent_commands(
                limit=50, allowed_zones=None if perm["is_admin"] else visible_zones
            )
            recent_faas = farm_db.get_recent_faas_events(
                limit=50, allowed_zones=None if perm["is_admin"] else visible_zones
            )

        return {
            "farm_id": fid,
            "farm_name": perm["farm_name"],
            "permission": perm,
            "visible_zones": visible_zones,
            "farm": farm,
            "version": version,
            "meta": meta,
            "history": history,
            "recent_commands": recent_commands,
            "recent_faas_events": recent_faas,
        }

    def get_scoped_history(
        self,
        user_id: int,
        farm_id: str,
        zone_scope: str = "ALL",
        limit: int = 288,
    ) -> List[dict]:
        """Return historical telemetry for whole farm (Admin) or selected zone(s) under strict RBAC."""
        perm = self.system_db.check_access(user_id, farm_id)
        fid = perm["farm_id"]
        user = self.system_db.get_user_by_id(user_id)
        uname = user["username"] if user else f"user-{user_id}"

        farm_db = self.get_farm_db(fid)
        with self._get_farm_lock(fid):
            _, farm, _ = self._load_or_init_farm_locked(farm_db, uname)
            all_zone_ids = list(farm.zones.keys())
            visible_zones = (
                all_zone_ids
                if perm["is_admin"]
                else [z for z in perm["allowed_zones"] if z in farm.zones]
            )
            scope = str(zone_scope or "ALL").strip()
            if perm["is_admin"]:
                if scope.upper() == "ALL":
                    return farm_db.get_farm_history(limit=limit)
                if scope in all_zone_ids:
                    return farm_db.get_zones_history([scope], limit=limit)
                raise LookupError(f"Zone '{scope}' not found in farm '{fid}'.")

            if scope.upper() in ("ALL", "PERMITTED_ALL"):
                return farm_db.get_zones_history(visible_zones, limit=limit)
            if scope in visible_zones:
                return farm_db.get_zones_history([scope], limit=limit)
            raise PermissionError(
                f"Access denied: Zone '{scope}' is outside your permitted zones."
            )

    def check_sync_status(
        self,
        user_id: int,
        farm_id: str,
        client_version: int,
        client_role: str,
        client_allowed_zones: List[str],
    ) -> dict:
        """Check whether DB version or user RBAC permissions changed since last UI load."""
        fid = validate_farm_id(farm_id)
        perm: Optional[dict] = None
        if self.redis is not None and self.redis.enabled:
            perm = self.redis.get_permission_cache(fid, user_id)
        if perm is None:
            perm = self.system_db.check_access(user_id, fid)
            if self.redis is not None and self.redis.enabled:
                self.redis.set_permission_cache(fid, user_id, perm)

        meta: Optional[dict] = None
        if self.redis is not None and self.redis.enabled:
            meta = self.redis.get_sync_meta(fid)
        if meta is None:
            farm_db = self.get_farm_db(perm["farm_id"])
            meta = farm_db.get_state_meta()
            if self.redis is not None and self.redis.enabled:
                self.redis.set_sync_meta(fid, meta)

        perm_changed = (
            perm["role"] != client_role
            or sorted(perm["allowed_zones"]) != sorted(client_allowed_zones)
        )
        return {
            "needs_reload": int(meta["version"]) != int(client_version),
            "perm_changed": perm_changed,
            "version": int(meta["version"]),
            "meta": meta,
            "permission": perm,
        }

    # ── RBAC Guards & Synchronized Mutations ─────────────────────────────────

    def _require_actor(self, user_id: int, farm_id: str) -> Tuple[dict, str]:
        perm = self.system_db.check_access(user_id, farm_id)
        user = self.system_db.get_user_by_id(user_id)
        uname = user["username"] if user else f"user-{user_id}"
        return perm, uname

    def _assert_action_permitted(
        self, perm: dict, action: str, target_zone: str
    ) -> str:
        act = str(action or "").lower().strip()
        if perm["role"] == "viewer":
            raise PermissionError("Viewer role is read-only and cannot modify farm controls.")
        if act in ADMIN_ONLY_ACTIONS:
            if not perm["is_admin"]:
                raise PermissionError(f"Only the Farm Admin can execute '{act}'.")
        elif act not in ZONE_SCOPED_ACTIONS:
            raise ValueError(f"Unsupported control action: '{act}'.")

        tz = str(target_zone or "ALL").strip()
        if not perm["is_admin"]:
            if tz.upper() == "ALL":
                raise PermissionError("Only the Farm Admin can execute farm-wide ('ALL') actions.")
            if tz not in perm["allowed_zones"]:
                raise PermissionError(f"Access denied: Zone '{tz}' is outside your permitted zones.")
        return act

    @staticmethod
    def _ensure_dry_soil_cleared_on_farm(farm: Farm, target_zone: str) -> None:
        targets = list(farm.zones.values()) if target_zone == "ALL" else [farm.zones[target_zone]]
        for z in targets:
            prof = get_crop_profile(z.crop.crop_type)
            s_props = get_soil_props(z.soil.soil_type)
            min_ok = min(s_props.saturation_pct - 2.0, prof.optimal_moisture_min_pct + 2.0)
            if z.soil.moisture_pct < min_ok:
                z.soil.moisture_pct = round(min_ok, 2)

    @staticmethod
    def _apply_remedy_on_farm(farm: Farm, action_type: str, target_zone: str) -> str:
        if action_type == "fix_low_reservoir":
            farm.apply_action("refill_reservoir", {"liters": 40000.0}, "ALL")
            return "Refilled main water reservoir by +40,000 L."
        if action_type == "fix_dry_soil":
            targets = list(farm.zones.values()) if target_zone == "ALL" else [farm.zones[target_zone]]
            avg_liters = 0.0
            for z in targets:
                prof = get_crop_profile(z.crop.crop_type)
                deficit = max(6.0, (prof.optimal_moisture_min_pct + 3.0) - z.soil.moisture_pct)
                liters = round(max(550.0, deficit * z.area_m2 * 0.72), 0)
                avg_liters = liters
                farm.apply_action("irrigate", {"liters": float(liters), "method": "drip"}, z.zone_id)
                farm.apply_action("set_mulch", {"active": True}, z.zone_id)
            return f"Applied {avg_liters:.0f} L drip irrigation & mulch to {target_zone}."
        if action_type == "fix_excess_water":
            farm.apply_action("drain_excess_water", {}, target_zone)
            return f"Drained excess water & closed rain roof in {target_zone}."
        if action_type == "fix_heat_stress":
            farm.apply_action("set_shade", {"shade_pct": 75.0}, target_zone)
            farm.apply_action("set_misting", {"active": True}, target_zone)
            farm.apply_action("set_ventilation", {"fan_pct": 85.0}, target_zone)
            return f"Deployed 75% shade, cooling mist, and 85% fans for {target_zone}."
        if action_type == "fix_cold_stress":
            targets = list(farm.zones.values()) if target_zone == "ALL" else [farm.zones[target_zone]]
            max_boost = 8.0
            for z in targets:
                prof = get_crop_profile(z.crop.crop_type)
                needed_boost = max(8.0, round(max(16.0, prof.optimal_temp_min_c + 1.0) - farm.environment.temperature_c, 1))
                max_boost = max(max_boost, needed_boost)
                farm.apply_action("set_heater", {"active": True, "boost_c": needed_boost}, z.zone_id)
                farm.apply_action("set_rain_cover", {"rain_cover_pct": 80.0}, z.zone_id)
            return f"Enabled frost heater +{max_boost:.1f}C and 80% cover for {target_zone}."
        if action_type == "fix_low_nitrogen":
            targets = list(farm.zones.values()) if target_zone == "ALL" else [farm.zones[target_zone]]
            for z in targets:
                needed_n = max(32.0, round(104.0 - z.nutrient.nitrogen_mg_kg, 1))
                if needed_n <= 32.0:
                    farm.apply_action("fertilize", {"preset": "balanced_npk_20_20_20"}, z.zone_id)
                else:
                    farm.apply_action("fertilize", {"n": needed_n, "p": 18.0, "k": 22.0}, z.zone_id)
            return f"Applied Balanced NPK 20-20-20 fertilizer to {target_zone}."
        if action_type == "fix_low_ph":
            targets = list(farm.zones.values()) if target_zone == "ALL" else [farm.zones[target_zone]]
            for z in targets:
                lime_kg = max(3.0, round((6.3 - z.nutrient.ph) / 0.20, 1))
                farm.apply_action("adjust_ph", {"lime_kg": lime_kg, "sulfur_kg": 0.0}, z.zone_id)
            return f"Applied agricultural lime to raise soil pH in {target_zone}."
        if action_type == "fix_high_ph":
            targets = list(farm.zones.values()) if target_zone == "ALL" else [farm.zones[target_zone]]
            for z in targets:
                sulfur_kg = max(2.5, round((z.nutrient.ph - 6.3) / 0.22, 1))
                farm.apply_action("adjust_ph", {"lime_kg": 0.0, "sulfur_kg": sulfur_kg}, z.zone_id)
            return f"Applied elemental sulfur to lower soil pH in {target_zone}."
        if action_type == "fix_fungal_risk":
            farm.apply_action("apply_fungicide", {}, target_zone)
            farm.apply_action("set_ventilation", {"fan_pct": 80.0}, target_zone)
            return f"Sprayed Bio-Fungicide and set fans to 80% for {target_zone}."
        return ""

    def execute_action(
        self,
        user_id: int,
        farm_id: str,
        action: str,
        params: Optional[dict] = None,
        target_zone: str = "ALL",
        advance_tick: bool = True,
        dt_minutes: int = 10,
    ) -> dict:
        """Apply one RBAC-verified control action, advance simulation, and sync to SQLite."""
        return self.execute_action_batch(
            user_id=user_id,
            farm_id=farm_id,
            actions=[(action, params or {})],
            target_zone=target_zone,
            advance_tick=advance_tick,
            dt_minutes=dt_minutes,
        )

    def execute_action_batch(
        self,
        user_id: int,
        farm_id: str,
        actions: List[Tuple[str, dict]],
        target_zone: str = "ALL",
        advance_tick: bool = True,
        dt_minutes: int = 10,
    ) -> dict:
        """Atomically apply multiple permitted actions in one locked DB transaction."""
        perm, uname = self._require_actor(user_id, farm_id)
        fid = perm["farm_id"]
        checked_actions = [
            (self._assert_action_permitted(perm, act, target_zone), dict(p or {}))
            for act, p in actions
        ]

        farm_db = self.get_farm_db(fid)
        lock = self._get_farm_lock(fid)
        results: List[dict] = []
        with lock:
            _, farm, _ = self._load_or_init_farm_locked(farm_db, uname)
            if target_zone != "ALL" and target_zone not in farm.zones:
                raise LookupError(f"Zone '{target_zone}' does not exist in farm '{fid}'.")

            is_drought_switch = False
            for act, p in checked_actions:
                res = farm.apply_action(act, p, target_zone)
                results.append(res)
                if act == "set_scenario" and str(p.get("scenario_id", "")) == "drought":
                    is_drought_switch = True
                farm_db.add_command_log(
                    action=act,
                    target_zone=target_zone,
                    params=p,
                    actor_username=uname,
                    timestamp=farm.current_timestamp_iso(),
                )
                if self.mqtt is not None:
                    try:
                        self.mqtt.publish(
                            "actuators/command",
                            {"actor": uname, "action": act, "target": target_zone, "params": p},
                        )
                    except Exception:
                        pass

            if is_drought_switch:
                for z in farm.zones.values():
                    z.soil.moisture_pct = round(max(13.5, z.soil.moisture_pct - 12.0), 2)
                self._advance_and_record_ticks(farm, farm_db, steps=6, dt_minutes=dt_minutes)
            elif advance_tick:
                self._advance_and_record_ticks(farm, farm_db, steps=1, dt_minutes=dt_minutes)

            new_version = self._save_state_locked(fid, farm_db, farm, uname)

        return {
            "status": "ok",
            "results": results,
            "version": new_version,
            "farm": farm,
        }

    def execute_scaled_watering(
        self,
        user_id: int,
        farm_id: str,
        target_zone: str,
        base_pct_boost: float = 8.0,
        method: str = "drip",
        clear_dry_threshold: bool = False,
    ) -> dict:
        """Apply area-scaled irrigation to permitted zone(s) and sync state to SQLite."""
        perm, uname = self._require_actor(user_id, farm_id)
        self._assert_action_permitted(perm, "irrigate", target_zone)
        fid = perm["farm_id"]

        farm_db = self.get_farm_db(fid)
        lock = self._get_farm_lock(fid)
        with lock:
            _, farm, _ = self._load_or_init_farm_locked(farm_db, uname)
            if target_zone != "ALL" and target_zone not in farm.zones:
                raise LookupError(f"Zone '{target_zone}' does not exist in farm '{fid}'.")
            targets = list(farm.zones.values()) if target_zone == "ALL" else [farm.zones[target_zone]]
            total_liters = 0.0
            for z in targets:
                prof = get_crop_profile(z.crop.crop_type)
                liters = round(max(250.0, z.area_m2 * base_pct_boost * 0.65), 0)
                if base_pct_boost >= 8.0 and z.soil.moisture_pct < prof.optimal_moisture_min_pct + 2.0:
                    deficit = (prof.optimal_moisture_min_pct + 3.0) - z.soil.moisture_pct
                    liters = max(liters, round(deficit * z.area_m2 * 0.72, 0))
                farm.apply_action("irrigate", {"liters": float(liters), "method": method}, z.zone_id)
                total_liters += liters

            self._advance_and_record_ticks(farm, farm_db, steps=1, dt_minutes=10)
            if clear_dry_threshold:
                self._ensure_dry_soil_cleared_on_farm(farm, target_zone)

            farm_db.add_command_log(
                action="irrigate_scaled",
                target_zone=target_zone,
                params={"liters": total_liters, "method": method, "boost_pct": base_pct_boost},
                actor_username=uname,
                timestamp=farm.current_timestamp_iso(),
            )
            new_version = self._save_state_locked(fid, farm_db, farm, uname)

        return {"status": "ok", "total_liters": total_liters, "version": new_version, "farm": farm}

    def execute_bulk_remedies(
        self,
        user_id: int,
        farm_id: str,
        alerts: List[Dict[str, str]],
    ) -> dict:
        """Execute one or multiple recommended alert fixes under RBAC and persist to DB."""
        perm, uname = self._require_actor(user_id, farm_id)
        if perm["role"] == "viewer":
            raise PermissionError("Viewer role is read-only and cannot apply fixes.")
        fid = perm["farm_id"]

        seen = set()
        permitted_alerts: List[Tuple[str, str]] = []
        for al in alerts:
            act_type = str(al.get("action_type", "none"))
            tz = str(al.get("target_zone", "ALL"))
            if act_type == "none" or (act_type, tz) in seen:
                continue
            if not perm["is_admin"]:
                if act_type == "fix_low_reservoir" or tz.upper() == "ALL":
                    raise PermissionError("Only the Farm Admin can apply farm-wide fixes.")
                if tz not in perm["allowed_zones"]:
                    raise PermissionError(f"Zone '{tz}' is outside your permitted zones.")
            seen.add((act_type, tz))
            permitted_alerts.append((act_type, tz))

        if not permitted_alerts:
            return {"status": "noop", "count": 0}

        farm_db = self.get_farm_db(fid)
        lock = self._get_farm_lock(fid)
        dry_targets: List[str] = []
        last_msg = ""
        with lock:
            _, farm, _ = self._load_or_init_farm_locked(farm_db, uname)
            for act_type, tz in permitted_alerts:
                last_msg = self._apply_remedy_on_farm(farm, act_type, tz)
                if act_type == "fix_dry_soil":
                    dry_targets.append(tz)
                farm_db.add_command_log(
                    action=act_type,
                    target_zone=tz,
                    params={},
                    actor_username=uname,
                    timestamp=farm.current_timestamp_iso(),
                )
            self._advance_and_record_ticks(farm, farm_db, steps=1, dt_minutes=10)
            for tz in dry_targets:
                self._ensure_dry_soil_cleared_on_farm(farm, tz)
            new_version = self._save_state_locked(fid, farm_db, farm, uname)

        return {
            "status": "ok",
            "count": len(permitted_alerts),
            "message": last_msg,
            "version": new_version,
            "farm": farm,
        }

    def step_farm(
        self,
        user_id: int,
        farm_id: str,
        steps: int = 1,
        dt_minutes: int = 10,
        is_autorun: bool = False,
    ) -> dict:
        """Advance farm simulation clock and persist synced state (Admin-only)."""
        perm, uname = self._require_actor(user_id, farm_id)
        if not perm["is_admin"]:
            raise PermissionError("Only the Farm Admin can advance simulation time.")
        fid = perm["farm_id"]
        farm_db = self.get_farm_db(fid)
        lock = self._get_farm_lock(fid)
        with lock:
            if is_autorun:
                now_ts = time.monotonic()
                if now_ts - self._last_autorun_ts.get(fid, 0.0) < 1.0:
                    ver, farm, _ = self._load_or_init_farm_locked(farm_db, uname)
                    return {"status": "throttled", "version": ver, "farm": farm}
                self._last_autorun_ts[fid] = now_ts

            _, farm, _ = self._load_or_init_farm_locked(farm_db, uname)
            self._advance_and_record_ticks(farm, farm_db, steps=steps, dt_minutes=dt_minutes)
            self._maybe_auto_prune(fid, farm_db)
            new_version = self._save_state_locked(fid, farm_db, farm, uname)

        return {"status": "ok", "version": new_version, "farm": farm}

    def reload_farm_map(
        self,
        user_id: int,
        farm_id: str,
        specs: List[ZoneSpec],
    ) -> dict:
        """Replace farm map geometry/zones cleanly and prune stale zone grants (Admin-only)."""
        perm, uname = self._require_actor(user_id, farm_id)
        if not perm["is_admin"]:
            raise PermissionError("Only the Farm Admin can regenerate or edit the farm map.")
        fid = perm["farm_id"]
        farm_db = self.get_farm_db(fid)
        lock = self._get_farm_lock(fid)
        with lock:
            _, old_farm, _ = self._load_or_init_farm_locked(farm_db, uname)
            init_start = old_farm.current_datetime() - timedelta(minutes=12 * 10)
            new_farm = Farm(
                scenario=old_farm.scenario,
                zone_specs=specs,
                seed=42,
                start_time=init_start,
            )
            new_farm.sampling_policy = old_farm.sampling_policy
            self._advance_and_record_ticks(
                new_farm, farm_db, steps=12, dt_minutes=10, publish_last_mqtt=False
            )
            self.system_db.prune_obsolete_zone_grants(fid, list(new_farm.zones.keys()))
            farm_db.add_command_log(
                "reload_map",
                "ALL",
                {"zones": len(new_farm.zones)},
                actor_username=uname,
                timestamp=new_farm.current_timestamp_iso(),
            )
            new_version = self._save_state_locked(fid, farm_db, new_farm, uname)
            if self.redis is not None and self.redis.enabled:
                self.redis.invalidate_farm(fid)
        return {"status": "ok", "version": new_version, "farm": new_farm}

    def update_plot_config(
        self,
        user_id: int,
        farm_id: str,
        zone_id: str,
        zone_name: str,
        crop_type: str,
        soil_type: str,
        irrigation_method: str,
        elevation_m: float,
        cond_preset: str = "keep",
    ) -> dict:
        """Update single plot metadata & soil preset inside synced farm DB (Admin-only)."""
        perm, uname = self._require_actor(user_id, farm_id)
        if not perm["is_admin"]:
            raise PermissionError("Only the Farm Admin can customize plot layout settings.")
        fid = perm["farm_id"]
        farm_db = self.get_farm_db(fid)
        lock = self._get_farm_lock(fid)
        with lock:
            _, farm, _ = self._load_or_init_farm_locked(farm_db, uname)
            if zone_id not in farm.zones:
                raise LookupError(f"Zone '{zone_id}' not found.")
            sel_z = farm.zones[zone_id]
            sel_z.zone_name = zone_name.strip() or sel_z.zone_name
            sel_z.crop.crop_type = crop_type
            sel_z.soil.soil_type = soil_type
            sel_z.actuators.irrigation_method = irrigation_method
            sel_z.elevation_m = float(elevation_m)
            if cond_preset == "optimal":
                sel_z.soil.moisture_pct = 32.0
                sel_z.nutrient.nitrogen_mg_kg = 110.0
                sel_z.nutrient.ph = 6.4
            elif cond_preset == "dry":
                sel_z.soil.moisture_pct = 15.0
            elif cond_preset == "wet":
                sel_z.soil.moisture_pct = 52.0
            elif cond_preset == "low_n":
                sel_z.nutrient.nitrogen_mg_kg = 62.0
            elif cond_preset == "acidic":
                sel_z.nutrient.ph = 5.0
            self._advance_and_record_ticks(farm, farm_db, steps=1, dt_minutes=10)
            farm_db.add_command_log(
                "update_plot_config",
                zone_id,
                {"crop": crop_type, "soil": soil_type, "preset": cond_preset},
                actor_username=uname,
                timestamp=farm.current_timestamp_iso(),
            )
            new_version = self._save_state_locked(fid, farm_db, farm, uname)
        return {"status": "ok", "version": new_version, "farm": farm}

    def reset_farm(
        self,
        user_id: int,
        farm_id: str,
        start_time: Optional[datetime] = None,
    ) -> dict:
        """Reset farm simulation & clear telemetry logs (Admin-only)."""
        perm, uname = self._require_actor(user_id, farm_id)
        if not perm["is_admin"]:
            raise PermissionError("Only the Farm Admin can reset the farm.")
        fid = perm["farm_id"]
        farm_db = self.get_farm_db(fid)
        lock = self._get_farm_lock(fid)
        with lock:
            farm_db.clear_logs()
            target_now = (start_time or datetime.now()).replace(tzinfo=None)
            init_start = target_now - timedelta(minutes=18 * 10)
            farm = self._init_farm_instance(scenario_id="normal", start_time=init_start)
            self._advance_and_record_ticks(
                farm, farm_db, steps=18, dt_minutes=10, publish_last_mqtt=False
            )
            farm_db.add_command_log(
                "reset_farm",
                "ALL",
                {},
                actor_username=uname,
                timestamp=farm.current_timestamp_iso(),
            )
            new_version = self._save_state_locked(fid, farm_db, farm, uname)
        return {"status": "ok", "version": new_version, "farm": farm}

    # ── Admin Member RBAC, 30-Day Retention & Farm Deletion ──────────────────

    def grant_permission(
        self,
        farm_id: str,
        acting_user_id: int,
        target_username: str,
        role: str,
        allowed_zones: List[str],
    ) -> dict:
        perm, _ = self._require_actor(acting_user_id, farm_id)
        if not perm["is_admin"]:
            raise PermissionError("Only the Farm Admin can manage member permissions.")
        fid = perm["farm_id"]
        farm_db = self.get_farm_db(fid)
        _, state_dict, _ = farm_db.load_state()
        if state_dict is not None:
            valid_zones = {zd["zone_id"] for zd in state_dict.get("zones", [])}
            invalid = [z for z in allowed_zones if z not in valid_zones]
            if invalid:
                raise ValueError(f"Unknown zone IDs for farm '{fid}': {', '.join(invalid)}")
        res = self.system_db.grant_permission(fid, acting_user_id, target_username, role, allowed_zones)
        if self.redis is not None and self.redis.enabled:
            self.redis.invalidate_farm(fid, user_id=res["user_id"])
        return res

    def revoke_permission(
        self, farm_id: str, acting_user_id: int, target_username: str
    ) -> bool:
        fid = validate_farm_id(farm_id)
        target = self.system_db.get_user_by_username(target_username)
        removed = self.system_db.revoke_permission(fid, acting_user_id, target_username)
        if removed and self.redis is not None and self.redis.enabled:
            self.redis.invalidate_farm(fid, user_id=target["id"] if target else None)
        return removed

    def list_farm_permissions(self, farm_id: str, acting_user_id: int) -> List[dict]:
        return self.system_db.list_farm_permissions(farm_id, acting_user_id)

    def get_farm_db_stats(self, farm_id: str, acting_user_id: int) -> dict:
        perm = self.system_db.check_access(acting_user_id, farm_id)
        if not perm["is_admin"]:
            raise PermissionError("Only the Farm Admin can inspect database statistics.")
        farm_db = self.get_farm_db(perm["farm_id"])
        return farm_db.get_db_stats()

    def run_retention_cleanup(
        self,
        farm_id: str,
        acting_user_id: int,
        retention_days: int = DEFAULT_RETENTION_DAYS,
        compact: bool = True,
    ) -> dict:
        perm = self.system_db.check_access(acting_user_id, farm_id)
        if not perm["is_admin"]:
            raise PermissionError("Only the Farm Admin can run database retention cleanup.")
        fid = perm["farm_id"]
        farm_db = self.get_farm_db(fid)
        with self._get_farm_lock(fid):
            return farm_db.prune_expired_logs(retention_days=retention_days, compact=compact)

    def seed_demo_expired_logs(
        self,
        farm_id: str,
        acting_user_id: int,
        days_old: int = 35,
        count: int = 50,
    ) -> dict:
        perm, uname = self._require_actor(acting_user_id, farm_id)
        if not perm["is_admin"]:
            raise PermissionError("Only the Farm Admin can seed demo expired logs.")
        fid = perm["farm_id"]
        farm_db = self.get_farm_db(fid)
        with self._get_farm_lock(fid):
            _, farm, _ = self._load_or_init_farm_locked(farm_db, uname)
            return farm_db.insert_demo_expired_logs(
                zone_ids=list(farm.zones.keys()),
                days_old=days_old,
                count=count,
            )

    def delete_farm(self, farm_id: str, acting_user_id: int) -> dict:
        """Permanently delete a farm's metadata and SQLite file (strictly Admin-only)."""
        fid = validate_farm_id(farm_id)
        lock = self._get_farm_lock(fid)
        with lock:
            deleted = self.system_db.delete_farm_record(fid, acting_user_id)
            farm_db = self.get_farm_db(fid)
            farm_db.delete_files()
            if self.redis is not None and self.redis.enabled:
                self.redis.invalidate_farm(fid)
        with self._locks_guard:
            self._farm_locks.pop(fid, None)
            self._last_prune_ts.pop(fid, None)
            self._last_autorun_ts.pop(fid, None)
        return deleted
