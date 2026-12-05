from __future__ import annotations

import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from sensors import AdaptiveSensorSuite
from simulation import Farm
from storage import Repository


def test_repository_farm_state_crud(tmp_path: Path) -> None:
    db_file = tmp_path / "state_test.db"
    repo = Repository(db_path=db_file)

    assert repo.load_farm_state("demo") is None

    state_v1 = {"schema_version": 1, "sim_minute": 540, "zones": {"Z-01": {"moisture": 31.5}}}
    repo.save_farm_state("demo", state_v1)
    repo.save_farm_state("other", {"schema_version": 1, "sim_minute": 600})

    assert repo.load_farm_state("demo") == state_v1

    state_v2 = {"schema_version": 1, "sim_minute": 550, "zones": {"Z-01": {"moisture": 34.2}}}
    repo.save_farm_state("demo", state_v2)
    assert repo.load_farm_state("demo") == state_v2

    with closing(sqlite3.connect(db_file)) as conn:
        count = conn.execute("SELECT COUNT(*) FROM farm_state WHERE farm_id = 'demo'").fetchone()[0]
    assert count == 1

    repo.delete_farm_state("demo")
    assert repo.load_farm_state("demo") is None
    assert repo.load_farm_state("other") == {"schema_version": 1, "sim_minute": 600}


def test_repository_memory_and_corrupt_json_handling(tmp_path: Path) -> None:
    mem_repo = Repository()
    assert mem_repo.load_farm_state("demo") is None
    mem_repo.save_farm_state("demo", {"sim_minute": 400})
    assert mem_repo.load_farm_state("demo") == {"sim_minute": 400}
    mem_repo.delete_farm_state("demo")
    assert mem_repo.load_farm_state("demo") is None

    db_file = tmp_path / "corrupt.db"
    repo = Repository(db_path=db_file)
    with closing(sqlite3.connect(db_file)) as conn:
        conn.execute(
            "INSERT INTO farm_state (farm_id, state_json) VALUES (?, ?)",
            ("demo", "{not-valid-json"),
        )
        conn.commit()
    assert repo.load_farm_state("demo") is None


def test_farm_state_roundtrip_and_exact_continuation() -> None:
    farm = Farm(seed=42)
    for _ in range(6):
        farm.step(dt_minutes=10)

    farm.apply_action("irrigate", {"liters": 450.0, "method": "drip"}, "Z-01")
    farm.apply_action("set_shade", {"shade_pct": 65.0}, "Z-01")
    farm.apply_action("fertilize", {"preset": "balanced_npk_20_20_20"}, "Z-02")
    farm.apply_action("apply_fungicide", {}, "Z-03")
    farm.apply_action(
        "set_sampling_policy",
        {
            "mode": "adaptive_diurnal",
            "morning_day_interval_minutes": 15,
            "evening_interval_minutes": 45,
            "night_interval_minutes": 90,
        },
    )
    farm.step(dt_minutes=10)

    # Queue pending actions before saving to verify pending queues also survive serialization
    farm.apply_action("fertilize", {"n": 20.0, "p": 10.0, "k": 15.0}, "Z-01")
    farm.apply_action("apply_fungicide", {}, "Z-02")

    raw_json = json.dumps(farm.to_state())
    loaded_dict = json.loads(raw_json)
    assert loaded_dict["schema_version"] == 1

    restored = Farm.from_state(loaded_dict)

    assert restored.sim_minute == farm.sim_minute
    assert restored.sim_start_time == farm.sim_start_time
    assert restored.step_count == farm.step_count
    assert restored.water.level_liters == farm.water.level_liters
    assert restored.sampling_policy.morning_day_interval_minutes == 15
    assert restored.sampling_policy.night_interval_minutes == 90

    first_zid = next(iter(restored.zones))
    assert restored.soil is restored.zones[first_zid].soil
    assert restored.nutrient is restored.zones[first_zid].nutrient
    assert restored.zones["Z-01"].actuators.shade_pct == 65.0

    # Advancing both original and restored farms must produce identical future states
    for _ in range(5):
        snap_orig = farm.step(dt_minutes=10)
        snap_rest = restored.step(dt_minutes=10)
        assert snap_rest["sim_minute"] == snap_orig["sim_minute"]
        assert snap_rest["environment"] == snap_orig["environment"]
        assert snap_rest["water"] == snap_orig["water"]
        assert snap_rest["zones"] == snap_orig["zones"]


def test_sensor_suite_state_roundtrip() -> None:
    farm = Farm(seed=42)
    suite = AdaptiveSensorSuite(list(farm.zones.keys()), seed=42)
    suite.set_zone_fault("Z-01", "stuck")
    suite.set_zone_fault("Z-02", "spike", magnitude=14.0)

    snap1 = farm.step(dt_minutes=10)
    suite.sample_farm(snap1, force=True)

    raw_json = json.dumps(suite.to_state())
    restored_suite = AdaptiveSensorSuite.from_state(json.loads(raw_json))

    snap2 = farm.step(dt_minutes=10)
    t_orig = suite.sample_farm(snap2, force=True)
    t_rest = restored_suite.sample_farm(snap2, force=True)
    assert t_orig == t_rest
    assert t_rest["zones"]["Z-01"]["soil_moisture"]["status"] == "STUCK_AT_FAULT"


def test_dashboard_persists_and_restores_across_sessions(tmp_path: Path, monkeypatch) -> None:
    from streamlit.testing.v1 import AppTest

    db_file = tmp_path / "dashboard_persist.db"
    monkeypatch.setenv("VFL_DB_PATH", str(db_file))
    monkeypatch.setenv("VFL_FARM_ID", "test_demo")
    # Avoid slow external/unreachable MQTT socket attempts if any broker host env is set
    monkeypatch.setenv("MQTT_BROKER_HOST", "127.0.0.1")
    monkeypatch.setenv("MQTT_BROKER_PORT", "19999")

    app_path = str(ROOT_DIR / "dashboard" / "app.py")

    # Session 1: Initial load -> navigate to controls -> apply irrigation
    at1 = AppTest.from_file(app_path, default_timeout=30)
    at1.run(timeout=30)
    assert not at1.exception
    initial_min = at1.session_state["farm"].sim_minute
    assert initial_min == 540  # 360 + 18 * 10

    at1.radio[0].set_value("controls").run(timeout=30)
    assert not at1.exception

    # Click "Apply Irrigation Now"
    irrigate_btn = next(b for b in at1.button if "Apply Irrigation Now" in b.label)
    irrigate_btn.click().run(timeout=30)
    assert not at1.exception

    saved_farm = at1.session_state["farm"]
    saved_minute = saved_farm.sim_minute
    saved_moisture = saved_farm.zones["Z-01"].soil.moisture_pct
    saved_water = saved_farm.water.level_liters
    saved_history_len = len(at1.session_state["history"])
    assert saved_minute == initial_min + 10

    # Session 2: Simulate closing tab / F5 / Pod restart by creating a brand-new AppTest session
    at2 = AppTest.from_file(app_path, default_timeout=30)
    at2.run(timeout=30)
    assert not at2.exception

    restored_farm = at2.session_state["farm"]
    assert at2.session_state["auto_run"] is False
    assert restored_farm.sim_minute == saved_minute
    assert restored_farm.zones["Z-01"].soil.moisture_pct == saved_moisture
    assert restored_farm.water.level_liters == saved_water
    assert len(at2.session_state["history"]) == saved_history_len

    # Advance +10 Min from restored state and confirm clock moves forward from saved_minute
    plus10_btn = next(b for b in at2.button if "+10 Min" in b.label)
    plus10_btn.click().run(timeout=30)
    assert not at2.exception
    assert at2.session_state["farm"].sim_minute == saved_minute + 10

    # Update sampling policy (non-tick path) and verify persistence in Session 3
    at2.radio[0].set_value("sensors").run(timeout=30)
    apply_sched_btn = next(b for b in at2.button if "Apply Sampling Schedule" in b.label)
    apply_sched_btn.click().run(timeout=30)
    assert not at2.exception

    at3 = AppTest.from_file(app_path, default_timeout=30)
    at3.run(timeout=30)
    assert not at3.exception
    assert at3.session_state["farm"].sim_minute == saved_minute + 10

    # Click Reset Farm -> clears persisted farm_state so next session starts clean at 540
    reset_btn = next(b for b in at3.button if "Reset Farm" in b.label)
    reset_btn.click().run(timeout=30)
    assert not at3.exception
    assert at3.session_state["farm"].sim_minute == 540
