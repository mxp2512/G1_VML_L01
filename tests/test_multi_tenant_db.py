from __future__ import annotations

import sys
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from simulation import Farm
from storage import DEFAULT_RETENTION_DAYS, FarmManager, SystemDB


def test_farm_state_roundtrip_serialization() -> None:
    farm = Farm(seed=42)
    farm.apply_action("set_scenario", {"scenario_id": "heat_wave"}, "ALL")
    farm.apply_action("set_misting", {"active": True}, "Z-01")
    farm.apply_action("set_shade", {"shade_pct": 70.0}, "Z-01")
    farm.apply_action("irrigate", {"liters": 420.0, "method": "drip"}, "Z-02")
    farm.apply_action("fertilize", {"preset": "balanced_npk_20_20_20"}, "Z-03")
    farm.step(dt_minutes=10)
    farm.step(dt_minutes=10)

    snapshot = farm.to_state_dict()
    restored = Farm.from_state_dict(snapshot)

    assert restored.to_state_dict() == snapshot
    assert restored.zones["Z-01"].actuators.misting_Active is True
    assert restored.zones["Z-01"].actuators.shade_pct == 70.0
    assert restored.env_sim.state is restored.environment
    assert restored.soil is restored.zones["Z-01"].soil
    assert restored.nutrient is restored.zones["Z-01"].nutrient

    snap_a = farm.step(dt_minutes=10)
    snap_b = restored.step(dt_minutes=10)
    assert snap_a["sim_minute"] == snap_b["sim_minute"]
    assert snap_a["environment"]["temperature_c"] == snap_b["environment"]["temperature_c"]
    assert snap_a["zones"]["Z-02"]["soil_moisture_pct"] == snap_b["zones"]["Z-02"]["soil_moisture_pct"]


def test_user_registration_and_authentication(tmp_path: Path) -> None:
    mgr = FarmManager(tmp_path, enable_mqtt=False)
    assert mgr.has_any_user() is False
    alice = mgr.register_user("Alice_01", "pass1234")
    assert alice["username"] == "Alice_01"
    assert alice["is_system_admin"] is True
    assert mgr.has_any_user() is True

    bob = mgr.register_user("Bob_02", "pass1234")
    assert bob["is_system_admin"] is False

    with pytest.raises(ValueError):
        mgr.register_user("alice_01", "otherpass")
    with pytest.raises(ValueError):
        mgr.register_user("x", "pass1234")
    with pytest.raises(ValueError):
        mgr.register_user("validuser", "12")

    auth_alice = mgr.authenticate_user("Alice_01", "pass1234")
    assert auth_alice is not None and auth_alice["is_system_admin"] is True
    auth_bob = mgr.authenticate_user("bob_02", "pass1234")
    assert auth_bob is not None and auth_bob["is_system_admin"] is False
    assert mgr.authenticate_user("ALICE_01", "pass1234") is not None
    assert mgr.authenticate_user("Alice_01", "wrongpass") is None
    assert mgr.authenticate_user("ghost", "pass1234") is None


def test_existing_system_db_migrates_first_user_to_system_admin(tmp_path: Path) -> None:
    import sqlite3

    db_path = tmp_path / "legacy_system.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        """
        CREATE TABLE users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE COLLATE NOCASE,
            password_hash TEXT NOT NULL,
            salt TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        "INSERT INTO users (username, password_hash, salt, created_at) VALUES ('first_owner', 'h1', 's1', '2026-01-01T00:00:00Z')"
    )
    conn.execute(
        "INSERT INTO users (username, password_hash, salt, created_at) VALUES ('second_user', 'h2', 's2', '2026-01-01T00:01:00Z')"
    )
    conn.commit()
    conn.close()

    sys_db = SystemDB(db_path)
    u1 = sys_db.get_user_by_username("first_owner")
    u2 = sys_db.get_user_by_username("second_user")
    assert u1 is not None and u1["is_system_admin"] is True
    assert u2 is not None and u2["is_system_admin"] is False


def test_farm_creation_unique_id_and_join_rbac(tmp_path: Path) -> None:
    mgr = FarmManager(tmp_path, enable_mqtt=False)
    admin = mgr.register_user("admin_a", "pass1234")
    bob = mgr.register_user("bob", "pass1234")

    # Multiplayer multi-owner: any registered user can create farms and also join others' farms
    farm1 = mgr.create_farm_for_user(admin["id"], "Highland Coffee")
    farm2 = mgr.create_farm_for_user(bob["id"], "Delta Greenhouse")
    fid1, fid2 = farm1["farm_id"], farm2["farm_id"]
    assert fid1 != fid2
    assert (tmp_path / "system.db").exists()
    assert (tmp_path / "farms" / f"{fid1}.db").exists()
    assert (tmp_path / "farms" / f"{fid2}.db").exists()

    with pytest.raises(LookupError):
        mgr.open_farm_by_id(bob["id"], "VFL-DOESNOTEXIST")

    with pytest.raises(PermissionError):
        mgr.open_farm_by_id(bob["id"], fid1)
    with pytest.raises(PermissionError):
        mgr.open_farm_by_id(admin["id"], fid2)

    mgr.grant_permission(fid1, admin["id"], "bob", "operator", ["Z-01", "Z-02"])
    mgr.grant_permission(fid2, bob["id"], "admin_a", "viewer", ["Z-03"])

    # Bob is operator on farm1 AND full admin on his own farm2
    ctx_bob_f1 = mgr.open_farm_by_id(bob["id"], fid1.lower())
    assert ctx_bob_f1["farm_id"] == fid1
    assert ctx_bob_f1["visible_zones"] == ["Z-01", "Z-02"]
    assert ctx_bob_f1["permission"]["is_admin"] is False
    assert ctx_bob_f1["permission"]["role"] == "operator"

    ctx_bob_f2 = mgr.open_farm_by_id(bob["id"], fid2)
    assert ctx_bob_f2["permission"]["is_admin"] is True

    # Admin_a is strictly read-only viewer on farm2 and cannot delete farm2
    ctx_adm_f2 = mgr.open_farm_by_id(admin["id"], fid2)
    assert ctx_adm_f2["permission"]["is_admin"] is False
    assert ctx_adm_f2["permission"]["role"] == "viewer"
    assert ctx_adm_f2["visible_zones"] == ["Z-03"]
    with pytest.raises(PermissionError):
        mgr.delete_farm(fid2, admin["id"])


def test_strict_rbac_enforcement_operator_and_viewer(tmp_path: Path) -> None:
    mgr = FarmManager(tmp_path, enable_mqtt=False)
    admin = mgr.register_user("owner", "pass1234")
    op = mgr.register_user("op_user", "pass1234")
    viewer = mgr.register_user("view_user", "pass1234")

    created = mgr.create_farm_for_user(admin["id"], "RBAC Farm")
    fid = created["farm_id"]
    mgr.grant_permission(fid, admin["id"], "op_user", "operator", ["Z-01"])
    mgr.grant_permission(fid, admin["id"], "view_user", "viewer", ["Z-01"])

    # Viewer cannot mutate anything
    with pytest.raises(PermissionError):
        mgr.execute_action(viewer["id"], fid, "irrigate", {"liters": 300.0}, "Z-01")
    with pytest.raises(PermissionError):
        mgr.execute_scaled_watering(viewer["id"], fid, "Z-01", 8.0)

    # Operator can control granted Z-01
    before_z1 = mgr.open_farm_by_id(op["id"], fid)["farm"].zones["Z-01"].soil.moisture_pct
    res = mgr.execute_action(op["id"], fid, "irrigate", {"liters": 500.0, "method": "drip"}, "Z-01")
    assert res["status"] == "ok"
    assert res["farm"].zones["Z-01"].soil.moisture_pct > before_z1

    # Operator blocked from ungranted zones, ALL, and admin actions
    for fn in (
        lambda: mgr.execute_action(op["id"], fid, "irrigate", {"liters": 300.0}, "Z-03"),
        lambda: mgr.execute_action(op["id"], fid, "set_shade", {"shade_pct": 50.0}, "ALL"),
        lambda: mgr.execute_action(op["id"], fid, "set_scenario", {"scenario_id": "drought"}, "ALL"),
        lambda: mgr.execute_action(op["id"], fid, "refill_reservoir", {"liters": 1000.0}, "ALL"),
        lambda: mgr.step_farm(op["id"], fid, steps=1),
        lambda: mgr.reset_farm(op["id"], fid),
        lambda: mgr.run_retention_cleanup(fid, op["id"]),
        lambda: mgr.grant_permission(fid, op["id"], "view_user", "operator", ["Z-01"]),
        lambda: mgr.delete_farm(fid, op["id"]),
    ):
        with pytest.raises(PermissionError):
            fn()

    # Check telemetry isolation: extreme watering in Z-09 must not leak into Z-01 zone history
    farm_db = mgr.get_farm_db(fid)
    mgr.execute_action(admin["id"], fid, "irrigate", {"liters": 2500.0, "method": "flood"}, "Z-09")
    mgr.step_farm(admin["id"], fid, steps=2, dt_minutes=10)

    z1_hist = farm_db.get_zones_history(["Z-01"], limit=50)
    z9_hist = farm_db.get_zones_history(["Z-09"], limit=50)
    assert len(z1_hist) == len(z9_hist) > 0
    assert z9_hist[-1]["avg_soil_moisture_pct"] != z1_hist[-1]["avg_soil_moisture_pct"]

    # Operator command history must exclude Z-09 and ALL actions
    op_cmds = mgr.open_farm_by_id(op["id"], fid)["recent_commands"]
    assert all(c["target_zone"] == "Z-01" for c in op_cmds)

    # Scoped chart history RBAC
    all_scoped = mgr.get_scoped_history(admin["id"], fid, "ALL")
    z1_scoped = mgr.get_scoped_history(admin["id"], fid, "Z-01")
    z9_scoped = mgr.get_scoped_history(admin["id"], fid, "Z-09")
    assert len(all_scoped) > 0 and len(z1_scoped) > 0 and len(z9_scoped) > 0
    assert z9_scoped[-1]["avg_soil_moisture_pct"] != z1_scoped[-1]["avg_soil_moisture_pct"]

    with pytest.raises(LookupError):
        mgr.get_scoped_history(admin["id"], fid, "Z-99")

    assert len(mgr.get_scoped_history(op["id"], fid, "Z-01")) > 0
    assert len(mgr.get_scoped_history(op["id"], fid, "PERMITTED_ALL")) > 0
    with pytest.raises(PermissionError):
        mgr.get_scoped_history(op["id"], fid, "Z-09")


def test_multi_user_db_sync_and_command_audit(tmp_path: Path) -> None:
    mgr = FarmManager(tmp_path, enable_mqtt=False)
    admin = mgr.register_user("admin", "pass1234")
    alice = mgr.register_user("alice", "pass1234")
    bob = mgr.register_user("bob", "pass1234")

    fid = mgr.create_farm_for_user(admin["id"], "Synced Twin")["farm_id"]
    mgr.grant_permission(fid, admin["id"], "alice", "operator", ["Z-01"])
    mgr.grant_permission(fid, admin["id"], "bob", "operator", ["Z-02"])

    admin_ctx_initial = mgr.open_farm_by_id(admin["id"], fid)
    v0 = admin_ctx_initial["version"]
    z1_before = admin_ctx_initial["farm"].zones["Z-01"].soil.moisture_pct

    # Alice irrigates Z-01
    mgr.execute_action(alice["id"], fid, "irrigate", {"liters": 600.0, "method": "drip"}, "Z-01")
    sync = mgr.check_sync_status(admin["id"], fid, v0, "admin", ["*"])
    assert sync["needs_reload"] is True
    assert sync["version"] == v0 + 1
    assert sync["meta"]["updated_by"] == "alice"

    admin_ctx_after = mgr.open_farm_by_id(admin["id"], fid)
    assert admin_ctx_after["farm"].zones["Z-01"].soil.moisture_pct > z1_before
    assert admin_ctx_after["recent_commands"][0]["actor_username"] == "alice"
    assert admin_ctx_after["recent_commands"][0]["target_zone"] == "Z-01"

    # Concurrent multi-thread mutations by Alice (Z-01) and Bob (Z-02)
    errors = []

    def worker(uid: int, zid: str) -> None:
        try:
            for _ in range(4):
                mgr.execute_action(uid, fid, "set_shade", {"shade_pct": 55.0}, zid)
        except Exception as exc:
            errors.append(exc)

    t1 = threading.Thread(target=worker, args=(alice["id"], "Z-01"))
    t2 = threading.Thread(target=worker, args=(bob["id"], "Z-02"))
    t1.start()
    t2.start()
    t1.join()
    t2.join()
    assert not errors
    latest_ctx = mgr.open_farm_by_id(admin["id"], fid)
    assert latest_ctx["version"] == v0 + 1 + 8


def test_30_day_rolling_retention_and_compaction(tmp_path: Path) -> None:
    mgr = FarmManager(tmp_path, enable_mqtt=False)
    admin = mgr.register_user("admin_ret", "pass1234")
    fid = mgr.create_farm_for_user(admin["id"], "Retention Farm", warmup_ticks=5)["farm_id"]
    farm_db = mgr.get_farm_db(fid)

    now_utc = datetime.now(timezone.utc)
    # Seed 100 expired records aged 35 days across all 4 log tables
    farm_db.insert_demo_expired_logs(["Z-01", "Z-02"], days_old=35, count=100, now_utc=now_utc)
    # Also insert 2 fresh records aged 5 days that MUST survive 30-day pruning
    fresh_iso = (now_utc - timedelta(days=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
    farm_db.add_faas_event({"sim_minute": 999, "zone_id": "Z-01"}, created_at=fresh_iso)
    farm_db.add_command_log("set_shade", "Z-01", {"shade_pct": 40}, "admin_ret", created_at=fresh_iso)

    before_stats = farm_db.get_db_stats()
    assert before_stats["counts"]["farm_telemetry"] == 5 + 100
    assert before_stats["counts"]["command_logs"] >= 102

    res = farm_db.prune_expired_logs(retention_days=DEFAULT_RETENTION_DAYS, now_utc=now_utc, compact=True)
    assert res["deleted_farm_telemetry"] == 100
    assert res["deleted_zone_telemetry"] == 100
    assert res["deleted_faas_events"] == 100
    assert res["deleted_command_logs"] == 100
    assert res["total_deleted"] == 400
    assert res["size_after_bytes"] <= res["size_before_bytes"]

    after_stats = farm_db.get_db_stats()
    assert after_stats["counts"]["farm_telemetry"] == 5
    assert after_stats["counts"]["faas_events"] == 1
    assert after_stats["version"] >= 1


def test_admin_only_delete_farm_removes_db_file(tmp_path: Path) -> None:
    mgr = FarmManager(tmp_path, enable_mqtt=False)
    admin = mgr.register_user("admin_del", "pass1234")
    member = mgr.register_user("member_del", "pass1234")
    fid = mgr.create_farm_for_user(admin["id"], "Disposable Farm")["farm_id"]
    mgr.grant_permission(fid, admin["id"], "member_del", "operator", ["Z-01"])

    db_file = tmp_path / "farms" / f"{fid}.db"
    assert db_file.exists()

    with pytest.raises(PermissionError):
        mgr.delete_farm(fid, member["id"])
    assert db_file.exists()

    mgr.delete_farm(fid, admin["id"])
    assert not db_file.exists()
    assert not Path(f"{db_file}-wal").exists()
    assert mgr.list_user_farms(admin["id"]) == []
    with pytest.raises(LookupError):
        mgr.open_farm_by_id(admin["id"], fid)


def test_realtime_clock_legacy_rebase_and_long_steps(tmp_path: Path) -> None:
    mgr = FarmManager(tmp_path, enable_mqtt=False)
    admin = mgr.register_user("clock_admin", "pass1234")

    # Cross-midnight warmup: 01:15:30 minus 180 min starts at previous day 22:15:30
    target_start = datetime(2026, 12, 10, 1, 15, 30)
    created = mgr.create_farm_for_user(admin["id"], "Clock Farm", start_time=target_start)
    fid = created["farm_id"]
    farm = created["farm"]
    assert farm.current_timestamp_iso() == "2026-12-10 01:15:30"
    assert (farm.sim_minute % 1440) == (1 * 60 + 15)

    # +1 Week (168 * 60m = 7 days)
    res_w = mgr.step_farm(admin["id"], fid, steps=168, dt_minutes=60)
    assert res_w["farm"].current_timestamp_iso() == "2026-12-17 01:15:30"

    # +1 Month (720 * 60m = 30 days)
    res_mo = mgr.step_farm(admin["id"], fid, steps=720, dt_minutes=60)
    assert res_mo["farm"].current_timestamp_iso() == "2027-01-16 01:15:30"

    # Reset re-anchors clock cleanly to provided local time
    res_rst = mgr.reset_farm(admin["id"], fid, start_time=datetime(2026, 12, 10, 21, 50, 12))
    assert res_rst["farm"].current_timestamp_iso() == "2026-12-10 21:50:12"

    # Legacy 2026-10-31 DB auto-rebases on open (once) and preserves later advances
    farm_db = mgr.get_farm_db(fid)
    _, state_dict, _ = farm_db.load_state()
    state_dict["sim_start_time"] = "2026-10-31T00:00:00"
    state_dict["sim_minute"] = 650
    farm_db.save_state(state_dict, updated_by="legacy_seed")

    reopened = mgr.open_farm_by_id(
        admin["id"], fid, client_now=datetime(2026, 12, 10, 21, 55, 0)
    )
    assert reopened["farm"].current_timestamp_iso() == "2026-12-10 21:55:00"
    assert reopened["farm"].sim_start_time.date() == datetime(2026, 12, 10).date()

    # Reopening later with a different wall-clock does NOT overwrite an already-migrated clock
    reopened2 = mgr.open_farm_by_id(
        admin["id"], fid, client_now=datetime(2026, 12, 11, 9, 30, 0)
    )
    assert reopened2["farm"].current_timestamp_iso() == "2026-12-10 21:55:00"


def test_dashboard_multi_user_rbac_and_admin_flow(tmp_path: Path, monkeypatch) -> None:
    from streamlit.testing.v1 import AppTest

    monkeypatch.setenv("VFL_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("VFL_ENABLE_MQTT", "0")

    mgr = FarmManager(tmp_path, enable_mqtt=False)
    app_path = str(ROOT_DIR / "dashboard" / "app.py")

    # 1. First user (Alice) registers on UI -> becomes sole System Admin -> creates farm
    at_admin = AppTest.from_file(app_path, default_timeout=30)
    at_admin.run(timeout=30)
    assert not at_admin.exception

    at_admin.text_input(key="auth_reg_user").set_value("alice_adm")
    at_admin.text_input(key="auth_reg_pw").set_value("pass1234")
    at_admin.text_input(key="auth_reg_pw2").set_value("pass1234")
    at_admin.button(key="btn_reg_submit").click().run(timeout=30)
    assert not at_admin.exception
    assert at_admin.session_state["auth_user"]["username"] == "alice_adm"
    assert at_admin.session_state["auth_user"]["is_system_admin"] is True

    # Register Bob AFTER Alice so Bob is a regular non-admin Member
    bob = mgr.register_user("bob_op", "pass1234")
    assert bob["is_system_admin"] is False

    at_admin.text_input(key="lobby_create_farm_name").set_value("UI RBAC Farm")
    at_admin.button(key="btn_create_farm").click().run(timeout=30)
    assert not at_admin.exception
    fid = at_admin.session_state["active_farm_id"]
    assert list(at_admin.radio[0].options) == [
        "1. Overview",
        "2. Farm Controls",
        "3. Charts & Trends",
        "4. Sensor Settings",
        "5. Map Generator",
        "6. Farm Admin & DB",
    ]

    # Navigate to Admin tab, grant Bob Z-01 access, and test 30-day retention demo
    at_admin.radio[0].set_value("admin").run(timeout=30)
    assert not at_admin.exception
    at_admin.text_input(key="adm_grant_uname").set_value("bob_op")
    at_admin.selectbox(key="adm_grant_role").set_value("operator")
    at_admin.multiselect(key="adm_grant_zones").set_value(["Z-01"])
    at_admin.button(key="btn_grant_perm").click().run(timeout=30)
    assert not at_admin.exception

    at_admin.button(key="btn_seed_expired").click().run(timeout=30)
    assert not at_admin.exception
    at_admin.button(key="btn_run_retention").click().run(timeout=30)
    assert not at_admin.exception

    # Admin Charts & Trends per-zone scope + 3-mode theme switcher
    at_admin.radio[0].set_value("charts").run(timeout=30)
    assert not at_admin.exception
    assert len(at_admin.selectbox(key="w_charts_scope").options) == 1 + len(at_admin.session_state["visible_zones"])
    at_admin.selectbox(key="w_charts_scope").set_value("Z-01").run(timeout=30)
    assert not at_admin.exception
    assert at_admin.session_state["w_charts_scope"] == "Z-01"
    for mode in ("dark", "light", "system"):
        at_admin.selectbox(key="w_theme_mode_ws").set_value(mode).run(timeout=30)
        assert not at_admin.exception
        assert at_admin.session_state["theme_mode"] == mode

    # Test +1 Week & +1 Month stepping + multi-day chart view (never hardcoded 2026-10-31)
    before_dt = at_admin.session_state["farm"].current_datetime()
    assert before_dt.date() != datetime(2026, 10, 31).date()
    at_admin.button(key="btn_step_1w").click().run(timeout=30)
    assert not at_admin.exception
    after_w_dt = at_admin.session_state["farm"].current_datetime()
    assert after_w_dt - before_dt == timedelta(days=7)

    at_admin.button(key="btn_step_1mo").click().run(timeout=30)
    assert not at_admin.exception
    after_mo_dt = at_admin.session_state["farm"].current_datetime()
    assert after_mo_dt - after_w_dt == timedelta(days=30)

    at_admin.radio[0].set_value("charts").run(timeout=30)
    assert not at_admin.exception

    # 2. Bob signs in in a separate AppTest session: sees BOTH Join Farm & Create Farm cards
    at_bob = AppTest.from_file(app_path, default_timeout=30)
    at_bob.run(timeout=30)
    at_bob.text_input(key="auth_login_user").set_value("bob_op")
    at_bob.text_input(key="auth_login_pw").set_value("pass1234")
    at_bob.button(key="btn_login_submit").click().run(timeout=30)
    assert not at_bob.exception
    assert at_bob.session_state["auth_user"]["username"] == "bob_op"
    assert any(b.key == "btn_open_farm_by_id" for b in at_bob.button)
    assert any(b.key == "btn_create_farm" for b in at_bob.button)

    at_bob.text_input(key="lobby_join_farm_id").set_value(fid)
    at_bob.button(key="btn_open_farm_by_id").click().run(timeout=30)
    assert not at_bob.exception
    assert at_bob.session_state["visible_zones"] == ["Z-01"]
    assert list(at_bob.radio[0].options) == [
        "1. Overview",
        "2. Farm Controls",
        "3. Charts & Trends",
        "4. Sensor Settings",
    ]
    for pg in ["overview", "controls", "charts", "sensors"]:
        at_bob.radio[0].set_value(pg).run(timeout=30)
        assert not at_bob.exception
