from __future__ import annotations
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from simulation import (
    Farm,
    Soil,
    Nutrient,
    Water,
    Scenario,
    load_scenario,
    compute_vpd_and_dew_point,
    compute_fao56_et0_mm_hr,
    step_soil_water_balance,
    step_nutrient_chemistry,
    parse_map_csv_text,
    load_map_from_csv,
    export_zones_to_csv_text,
    generate_custom_grid_map,
)
from sensors import AdaptiveSensorSuite, SensorFaultConfig
from communication import MQTTClient
from storage import Repository
from analytics import average, compute_adaptive_sampling_economics, evaluate_agronomic_alerts
from api.server import faas_stateless_ingest, FaaSTelemetryEvent


def test_vpd_and_et0_physics() -> None:
    vpd_cool, dp_cool = compute_vpd_and_dew_point(22.0, 80.0)
    vpd_hot, dp_hot = compute_vpd_and_dew_point(36.0, 35.0)
    assert vpd_hot > vpd_cool > 0.0
    assert dp_cool < 22.0

    et0_night = compute_fao56_et0_mm_hr(20.0, 85.0, 1.0, 0.0)
    et0_midday = compute_fao56_et0_mm_hr(34.0, 45.0, 3.0, 750.0)
    assert et0_midday > et0_night >= 0.0


def test_soil_water_balance_and_shading_mulch() -> None:
    s_open = Soil(moisture_pct=30.0, soil_temp_c=26.0, soil_type="loam")
    s_shaded = Soil(moisture_pct=30.0, soil_temp_c=26.0, soil_type="loam")

    next_open = step_soil_water_balance(
        s_open, air_temp_c=35.0, et0_mm_hr=0.75, kc=1.1,
        rainfall_mm=0.0, irrigation_mm=0.0, irrigation_method="drip",
        shade_pct=0.0, rain_cover_pct=0.0, mulch_active=False,
        windbreak_active=False, slope_deg=2.0, dt_minutes=60,
    )
    next_shaded = step_soil_water_balance(
        s_shaded, air_temp_c=35.0, et0_mm_hr=0.75, kc=1.1,
        rainfall_mm=0.0, irrigation_mm=0.0, irrigation_method="drip",
        shade_pct=70.0, rain_cover_pct=0.0, mulch_active=True,
        windbreak_active=True, slope_deg=2.0, dt_minutes=60,
    )
    assert next_shaded.moisture_pct > next_open.moisture_pct
    assert next_shaded.soil_temp_c < next_open.soil_temp_c

    irrigated = step_soil_water_balance(
        s_open, air_temp_c=28.0, et0_mm_hr=0.3, kc=1.0,
        rainfall_mm=0.0, irrigation_mm=15.0, irrigation_method="drip",
        shade_pct=20.0, rain_cover_pct=0.0, mulch_active=True,
        windbreak_active=False, slope_deg=2.0, dt_minutes=10,
    )
    assert irrigated.moisture_pct > s_open.moisture_pct


def test_nutrient_npk_ph_and_salinity_flush() -> None:
    nut = Nutrient(nitrogen_mg_kg=80.0, phosphorus_mg_kg=40.0, potassium_mg_kg=60.0, ph=5.1, ec_ds_m=2.8)
    after_fert = step_nutrient_chemistry(
        nut, soil_moisture_pct=32.0, soil_temp_c=25.0, solar_par_umol=900.0,
        water_stress_ks=1.0, drainage_mm=0.0, runoff_mm=0.0,
        rain_mm=0.0, rain_ph=6.2, uptake_n_hr=0.14, uptake_p_hr=0.05,
        uptake_k_hr=0.16, leaching_factor=0.015,
        added_n=25.0, added_p=15.0, added_k=20.0, lime_kg_100m2=3.0,
        dt_minutes=10,
    )
    assert after_fert.nitrogen_mg_kg > nut.nitrogen_mg_kg
    assert after_fert.ph > nut.ph

    after_flush = step_nutrient_chemistry(
        after_fert, soil_moisture_pct=38.0, soil_temp_c=25.0, solar_par_umol=500.0,
        water_stress_ks=1.0, drainage_mm=5.0, runoff_mm=0.0,
        rain_mm=0.0, rain_ph=6.2, uptake_n_hr=0.1, uptake_p_hr=0.04,
        uptake_k_hr=0.1, leaching_factor=0.02, flushing_mm=20.0, dt_minutes=10,
    )
    assert after_flush.ec_ds_m < after_fert.ec_ds_m


def test_adaptive_diurnal_sampling_schedule() -> None:
    farm = Farm(seed=42)
    morning_iv, _ = farm.sampling_policy.get_interval_minutes(8.5)
    evening_iv, _ = farm.sampling_policy.get_interval_minutes(19.5)
    night_iv, _ = farm.sampling_policy.get_interval_minutes(2.0)

    assert morning_iv == 10
    assert evening_iv == 30
    assert night_iv == 60

    for _ in range(144):
        farm.step(dt_minutes=10)

    assert farm.total_sensor_samples_taken == 88
    assert farm.total_samples_saved_by_adaptive == 56


def test_csv_map_loading_and_custom_grid() -> None:
    grid_specs = generate_custom_grid_map(rows=2, cols=3, default_crop="Diverse", default_soil="diverse")
    assert len(grid_specs) == 6
    csv_text = export_zones_to_csv_text(grid_specs)
    parsed_specs, errors = parse_map_csv_text(csv_text)
    assert len(errors) == 0
    assert len(parsed_specs) == 6
    assert parsed_specs[0].zone_id == "Z-01"


def test_farm_actuators_and_scenarios() -> None:
    farm = Farm(seed=42)
    farm.apply_action("set_auto_control", {"enabled": False}, "ALL")
    farm.apply_action("set_shade", {"shade_pct": 75.0}, "Z-01")
    assert farm.zones["Z-01"].actuators.shade_pct == 75.0

    farm.apply_action("set_rain_cover", {"rain_cover_pct": 100.0}, "Z-02")
    assert farm.zones["Z-02"].actuators.rain_cover_pct == 100.0

    prev_m = farm.zones["Z-01"].soil.moisture_pct
    farm.apply_action("irrigate", {"liters": 500.0, "method": "drip"}, "Z-01")
    farm.step(dt_minutes=10)
    assert farm.zones["Z-01"].soil.moisture_pct > prev_m

    farm.apply_action("set_scenario", {"scenario_id": "drought"})
    assert farm.scenario.id == "drought"


def test_sensor_suite_and_mqtt_repository(tmp_path: Path) -> None:
    farm = Farm(seed=42)
    suite = AdaptiveSensorSuite(list(farm.zones.keys()), seed=42)
    snap = farm.step(dt_minutes=10)
    telemetry = suite.sample_farm(snap, force=True)
    assert telemetry is not None
    assert "weather_station" in telemetry
    assert "Z-01" in telemetry["zones"]

    mqtt = MQTTClient()
    frame = mqtt.publish("telemetry", telemetry)
    assert frame["bytes"] > 100

    db_file = tmp_path / "test_vfl.db"
    repo = Repository(db_path=db_file)
    repo.add(farm.aggregate_metrics())
    assert len(list(repo.all())) == 1
    assert db_file.exists()


def test_faas_economics_and_endpoint() -> None:
    econ = compute_adaptive_sampling_economics(num_zones=9)
    assert econ["adaptive_samples_per_zone_day"] == 88
    assert econ["fixed_10m_samples_per_zone_day"] == 144
    assert econ["bandwidth_and_battery_saved_pct"] > 38.0
    assert econ["faas_adaptive_monthly_usd"] < econ["iaas_always_on_pod_monthly_usd"]

    res = faas_stateless_ingest(FaaSTelemetryEvent(zone_id="Z-01", soil_moisture_pct=18.0))
    assert res["recommended_actuator_action"] == "TRIGGER_DRIP_IRRIGATION"
    assert average([10.0, 20.0, 30.0]) == 20.0


def test_dashboard_renders_cleanly(tmp_path: Path, monkeypatch) -> None:
    from streamlit.testing.v1 import AppTest
    from storage import FarmManager

    monkeypatch.setenv("VFL_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("VFL_ENABLE_MQTT", "0")

    mgr = FarmManager(tmp_path, enable_mqtt=False)
    admin = mgr.register_user("demo_admin", "secret123")
    created = mgr.create_farm_for_user(admin["id"], "Demo Cloud Farm")
    fid = created["farm_id"]

    app_path = str(ROOT_DIR / "dashboard" / "app.py")
    at = AppTest.from_file(app_path, default_timeout=30)
    at.run(timeout=30)
    assert not at.exception
    assert at.session_state["lang"] == "en"

    at.text_input(key="auth_login_user").set_value("demo_admin")
    at.text_input(key="auth_login_pw").set_value("secret123")
    at.button(key="btn_login_submit").click().run(timeout=30)
    assert not at.exception
    assert at.session_state["auth_user"]["username"] == "demo_admin"

    at.button(key=f"btn_lobby_open_0_{fid}").click().run(timeout=30)
    assert not at.exception
    assert at.session_state["active_farm_id"] == fid
    assert len(at.button) >= 8

    for page_key in ["overview", "controls", "charts", "sensors", "map_gen", "admin"]:
        at.radio[0].set_value(page_key).run(timeout=30)
        assert not at.exception

    at.button(key="btn_lang_toggle").click().run(timeout=30)
    assert at.session_state["lang"] == "vi"
    assert not at.exception
