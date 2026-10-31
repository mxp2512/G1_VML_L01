from __future__ import annotations
import os
import sys
import time
from pathlib import Path
from typing import Dict, List, Any

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import streamlit as st

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from simulation import (
    Farm,
    ZoneSpec,
    MAP_CSV_COLUMNS,
    MAP_CSV_SCHEMA_SPEC,
    FERTILIZER_PRESETS,
    CROP_PROFILES,
    SOIL_HYDRAULIC_TABLE,
    IRRIGATION_EFFICIENCY,
    load_scenario,
    list_scenarios,
    parse_map_csv_text,
    load_map_from_csv,
    export_zones_to_csv_text,
    generate_default_zones,
    generate_custom_grid_map,
)
from sensors import AdaptiveSensorSuite, SensorFaultConfig
from communication import MQTTClient
from storage import Repository
from analytics import (
    compute_series_stats,
    compute_adaptive_sampling_economics,
    evaluate_agronomic_alerts,
)


GOOGLE_CSS = (
    "<style>"
    "@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Roboto+Mono:wght@400;500;600&display=swap');"
    "html, body, [class*='css'] { font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif; color: rgb(32, 33, 36); }"
    ".stApp { background-color: rgb(248, 249, 250); }"
    ".g-topbar { background: rgb(255, 255, 255); border: 1px solid rgb(218, 220, 224); border-radius: 12px; padding: 16px 22px; margin-bottom: 16px; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 12px; box-shadow: 0 1px 3px rgba(60, 64, 67, 0.08); }"
    ".g-brand { display: flex; align-items: center; gap: 12px; }"
    ".g-logo { width: 40px; height: 40px; border-radius: 10px; background: linear-gradient(135deg, rgb(26, 115, 232), rgb(52, 168, 83)); color: white; display: flex; align-items: center; justify-content: center; font-weight: 700; font-size: 18px; }"
    ".g-title { font-size: 20px; font-weight: 700; color: rgb(32, 33, 36); margin: 0; line-height: 1.2; }"
    ".g-subtitle { font-size: 12.5px; color: rgb(95, 99, 104); margin: 2px 0 0 0; }"
    ".g-chips { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }"
    ".g-chip { padding: 6px 12px; border-radius: 999px; font-size: 12px; font-weight: 600; display: inline-flex; align-items: center; gap: 6px; border: 1px solid transparent; }"
    ".g-chip-blue { background: rgba(26, 115, 232, 0.1); color: rgb(25, 103, 210); border-color: rgba(26, 115, 232, 0.25); }"
    ".g-chip-green { background: rgba(30, 142, 62, 0.1); color: rgb(19, 115, 51); border-color: rgba(30, 142, 62, 0.25); }"
    ".g-chip-amber { background: rgba(249, 171, 0, 0.14); color: rgb(176, 96, 0); border-color: rgba(249, 171, 0, 0.35); }"
    ".g-chip-red { background: rgba(217, 48, 37, 0.1); color: rgb(197, 34, 31); border-color: rgba(217, 48, 37, 0.25); }"
    ".g-chip-purple { background: rgba(147, 52, 230, 0.1); color: rgb(118, 39, 187); border-color: rgba(147, 52, 230, 0.25); }"
    ".g-card { background: rgb(255, 255, 255); border: 1px solid rgb(218, 220, 224); border-radius: 12px; padding: 16px 18px; margin-bottom: 12px; box-shadow: 0 1px 2px rgba(60, 64, 67, 0.06); }"
    ".g-kpi-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(155px, 1fr)); gap: 10px; margin-bottom: 14px; }"
    ".g-kpi { background: rgb(255, 255, 255); border: 1px solid rgb(218, 220, 224); border-radius: 10px; padding: 12px 14px; transition: box-shadow 0.15s ease; }"
    ".g-kpi:hover { box-shadow: 0 4px 10px rgba(60, 64, 67, 0.12); }"
    ".g-kpi-label { font-size: 11px; font-weight: 600; text-transform: uppercase; letter-spacing: 0.4px; color: rgb(95, 99, 104); margin-bottom: 4px; }"
    ".g-kpi-val { font-size: 21px; font-weight: 700; color: rgb(32, 33, 36); font-family: 'Roboto Mono', monospace; }"
    ".g-kpi-sub { font-size: 11.5px; color: rgb(95, 99, 104); margin-top: 3px; }"
    ".g-section-hdr { font-size: 15px; font-weight: 700; color: rgb(32, 33, 36); margin: 8px 0 10px 0; padding-bottom: 6px; border-bottom: 2px solid rgb(232, 234, 237); display: flex; justify-content: space-between; align-items: center; }"
    ".g-alert-crit { background: rgb(252, 232, 230); border-left: 4px solid rgb(217, 48, 37); padding: 10px 14px; border-radius: 6px; margin-bottom: 8px; font-size: 13px; }"
    ".g-alert-warn { background: rgb(254, 247, 224); border-left: 4px solid rgb(249, 171, 0); padding: 10px 14px; border-radius: 6px; margin-bottom: 8px; font-size: 13px; }"
    ".g-alert-ok { background: rgb(230, 244, 234); border-left: 4px solid rgb(30, 142, 62); padding: 10px 14px; border-radius: 6px; margin-bottom: 8px; font-size: 13px; }"
    "</style>"
)


def init_session_state() -> None:
    if "initialized" in st.session_state:
        return

    default_map_path = ROOT_DIR / "config" / "maps" / "default_farm_map.csv"
    specs = load_map_from_csv(default_map_path)
    scenario = load_scenario("normal", ROOT_DIR / "config")
    farm = Farm(scenario=scenario, zone_specs=specs, seed=42)
    sensors = AdaptiveSensorSuite(list(farm.zones.keys()), seed=42)
    mqtt_client = MQTTClient(
        host=os.getenv("MQTT_BROKER_HOST", "localhost"),
        port=int(os.getenv("MQTT_BROKER_PORT", "1883")),
    )
    mqtt_client.connect()
    repo = Repository(db_path=ROOT_DIR / "data" / "virtual_farm_lab.db")

    zone_history: Dict[str, List[dict]] = {zid: [] for zid in farm.zones}
    sensor_history: List[dict] = []

    for _ in range(36):
        snap = farm.step(dt_minutes=10)
        agg = farm.aggregate_metrics()
        repo.add(agg)
        for zid, zf in snap["zones"].items():
            zone_history.setdefault(zid, []).append({"timestamp": snap["timestamp"], "sim_minute": snap["sim_minute"], **zf})
        s_frame = sensors.sample_farm(snap)
        if s_frame is not None:
            mqtt_client.publish("telemetry", s_frame)
            sensor_history.append(s_frame)

    st.session_state.initialized = True
    st.session_state.farm = farm
    st.session_state.sensors = sensors
    st.session_state.mqtt = mqtt_client
    st.session_state.repo = repo
    st.session_state.zone_history = zone_history
    st.session_state.sensor_history = sensor_history
    st.session_state.auto_run = False
    st.session_state.selected_zone = list(farm.zones.keys())[0]


def execute_sim_steps(n_steps: int = 1, dt_minutes: int = 10) -> None:
    farm: Farm = st.session_state.farm
    sensors: AdaptiveSensorSuite = st.session_state.sensors
    mqtt_client: MQTTClient = st.session_state.mqtt
    repo: Repository = st.session_state.repo
    zone_history: Dict[str, List[dict]] = st.session_state.zone_history
    sensor_history: List[dict] = st.session_state.sensor_history

    for _ in range(max(1, n_steps)):
        snap = farm.step(dt_minutes=dt_minutes)
        agg = farm.aggregate_metrics()
        repo.add(agg)
        for zid, zf in snap["zones"].items():
            hist_list = zone_history.setdefault(zid, [])
            hist_list.append({"timestamp": snap["timestamp"], "sim_minute": snap["sim_minute"], **zf})
            if len(hist_list) > 500:
                hist_list.pop(0)
        s_frame = sensors.sample_farm(snap)
        if s_frame is not None:
            mqtt_client.publish("telemetry", s_frame)
            sensor_history.append(s_frame)
            if len(sensor_history) > 300:
                sensor_history.pop(0)


def reset_simulation(map_specs: List[ZoneSpec] | None = None, scenario_id: str = "normal") -> None:
    specs = map_specs if map_specs is not None else st.session_state.farm.export_current_map_Specs()
    sc = load_scenario(scenario_id, ROOT_DIR / "config")
    farm = Farm(scenario=sc, zone_specs=specs, seed=42)
    sensors = AdaptiveSensorSuite(list(farm.zones.keys()), seed=42)
    repo: Repository = st.session_state.repo
    repo.clear()
    st.session_state.farm = farm
    st.session_state.sensors = sensors
    st.session_state.zone_history = {zid: [] for zid in farm.zones}
    st.session_state.sensor_history = []
    st.session_state.selected_zone = list(farm.zones.keys())[0]
    execute_sim_steps(12, 10)


def render_top_bar(farm: Farm, mqtt_client: MQTTClient) -> None:
    agg = farm.aggregate_metrics()
    day_num = (farm.sim_minute // 1440) + 1
    hour_int = int((farm.sim_minute % 1440) // 60)
    min_int = int(farm.sim_minute % 60)
    phase_icon = "☀️ Ban Ngày (Quang hợp & Bốc hơi cao)" if agg["is_daytime"] else "🌙 Ban Đêm (Ngủ nghỉ & Tiết kiệm năng lượng)"
    phase_cls = "g-chip-amber" if agg["is_daytime"] else "g-chip-purple"
    samp_min = agg["sampling_interval_min"]
    samp_cls = "g-chip-blue" if samp_min <= 10 else "g-chip-green"
    mqtt_status = mqtt_client.status_summary()

    html = (
        "<div class='g-topbar'>"
        "<div class='g-brand'>"
        "<div class='g-logo'>VFL</div>"
        "<div>"
        "<div class='g-title'>Google Cloud Agro-Twin • Virtual Farm Lab</div>"
        "<div class='g-subtitle'>Nền tảng Mô phỏng Nông nghiệp Thông minh Đa phân vùng, Cảm biến Thích nghi & Điện toán Đám mây</div>"
        "</div>"
        "</div>"
        "<div class='g-chips'>"
        f"<span class='g-chip g-chip-blue'>🕒 Ngày {day_num} • {hour_int:02d}:{min_int:02d}</span>"
        f"<span class='g-chip {phase_cls}'>{phase_icon}</span>"
        f"<span class='g-chip {samp_cls}'>📡 Chu kỳ lấy mẫu Sensor: {samp_min} phút/lần</span>"
        f"<span class='g-chip g-chip-green'>🌦️ Kịch bản: {agg['scenario_name']}</span>"
        f"<span class='g-chip g-chip-blue'>📨 MQTT Frames: {mqtt_status['messages_published']} ({mqtt_status['mode']})</span>"
        "</div>"
        "</div>"
    )
    st.markdown(html, unsafe_allow_html=True)


def render_kpi_strip(farm: Farm) -> None:
    agg = farm.aggregate_metrics()
    html = (
        "<div class='g-kpi-grid'>"
        f"<div class='g-kpi'><div class='g-kpi-label'>Nhiệt độ Không khí / Đất</div>"
        f"<div class='g-kpi-val'>{agg['air_temp_c']:.1f}°C</div>"
        f"<div class='g-kpi-sub'>Đất TB: {agg['avg_soil_temp_c']:.1f}°C • Độ ẩm KK: {agg['humidity_pct']:.0f}%</div></div>"
        f"<div class='g-kpi'><div class='g-kpi-label'>Độ ẩm Đất Trung bình</div>"
        f"<div class='g-kpi-val'>{agg['avg_soil_moisture_pct']:.1f}%</div>"
        f"<div class='g-kpi-sub'>ET₀ FAO-56: {agg['et0_mm_hr']:.2f} mm/h • Mưa: {agg['rainfall_mm']:.1f} mm</div></div>"
        f"<div class='g-kpi'><div class='g-kpi-label'>Áp suất Thâm hụt Hơi (VPD)</div>"
        f"<div class='g-kpi-val'>{agg['vpd_kpa']:.2f} kPa</div>"
        f"<div class='g-kpi-sub'>Tối ưu: 0.65–1.35 kPa • Gió: {agg['wind_speed_ms']:.1f} m/s</div></div>"
        f"<div class='g-kpi'><div class='g-kpi-label'>Bức xạ Quang hợp PAR</div>"
        f"<div class='g-kpi-val'>{agg['solar_par_umol']:.0f}</div>"
        f"<div class='g-kpi-sub'>µmol/m²/s • CO₂: {agg['co2_ppm']:.0f} ppm</div></div>"
        f"<div class='g-kpi'><div class='g-kpi-label'>Dinh dưỡng N - P - K</div>"
        f"<div class='g-kpi-val'>{agg['avg_nitrogen_mg_kg']:.0f}/{agg['avg_phosphorus_mg_kg']:.0f}/{agg['avg_potassium_mg_kg']:.0f}</div>"
        f"<div class='g-kpi-sub'>mg/kg • pH: {agg['avg_soil_ph']:.2f} • EC: {agg['avg_soil_ec_ds_m']:.2f} dS/m</div></div>"
        f"<div class='g-kpi'><div class='g-kpi-label'>Sức khỏe Cây & Sinh khối</div>"
        f"<div class='g-kpi-val'>{agg['avg_crop_health_pct']:.1f}%</div>"
        f"<div class='g-kpi-sub'>Sinh khối: {agg['avg_biomass_g_m2']:.0f} g/m² • Nguy cơ bệnh: {agg['avg_disease_risk_pct']:.1f}%</div></div>"
        f"<div class='g-kpi'><div class='g-kpi-label'>Hồ chứa Nước & Điện năng</div>"
        f"<div class='g-kpi-val'>{agg['reservoir_liters']:,.0f} L</div>"
        f"<div class='g-kpi-sub'>Đã tưới: {agg['total_irrigation_liters']:,.0f}L • Điện: {agg['total_energy_kwh']:.2f} kWh</div></div>"
        f"<div class='g-kpi'><div class='g-kpi-label'>Tiết kiệm Mẫu Cảm biến</div>"
        f"<div class='g-kpi-val'>{agg['samples_taken']} mẫu</div>"
        f"<div class='g-kpi-sub'>Đã tiết kiệm ban đêm: {agg['samples_saved']} lần phát</div></div>"
        "</div>"
    )
    st.markdown(html, unsafe_allow_html=True)


def build_spatial_heatmap(farm: Farm, metric_key: str, metric_title: str, colorscale: str) -> go.Figure:
    zones = list(farm.zones.values())
    max_r = max(z.row for z in zones) + 1
    max_c = max(z.col for z in zones) + 1

    z_matrix = np.full((max_r, max_c), np.nan)
    text_matrix = [["" for _ in range(max_c)] for _ in range(max_r)]
    custom_hover = [["" for _ in range(max_c)] for _ in range(max_r)]

    for z in zones:
        zf = z.flat_summary()
        val = float(zf.get(metric_key, 0.0))
        z_matrix[z.row, z.col] = val
        shade_badge = f"⛱️Che:{z.actuators.shade_pct:.0f}%" if z.actuators.shade_pct > 0 else "☀️Mở"
        roof_badge = f"🏠Mái:{z.actuators.rain_cover_pct:.0f}%" if z.actuators.rain_cover_pct > 0 else ""
        mulch_badge = "🍂Phủ gốc" if z.actuators.mulch_active else ""
        text_matrix[z.row][z.col] = (
            f"<b>{z.zone_id}: {z.crop.crop_type}</b><br>"
            f"{val:.1f} ({z.soil.soil_type})<br>"
            f"Độ cao: {z.elevation_m:.1f}m | {shade_badge} {roof_badge} {mulch_badge}"
        )
        custom_hover[z.row][z.col] = (
            f"<b>{z.zone_id} — {z.zone_name}</b><br>"
            f"Cây trồng: {z.crop.crop_type} ({z.crop.growth_stage})<br>"
            f"Loại đất: {z.soil.soil_type} | Độ cao: {z.elevation_m}m | Độ dốc: {z.slope_deg}°<br>"
            f"Độ ẩm đất: {z.soil.moisture_pct:.1f}% | Nhiệt độ vùng: {z.local_air_temp_c:.1f}°C<br>"
            f"VPD: {z.local_vpd_kpa:.2f} kPa | PAR: {z.local_par_umol:.0f} µmol/m²/s<br>"
            f"NPK: {z.nutrient.nitrogen_mg_kg:.0f}/{z.nutrient.phosphorus_mg_kg:.0f}/{z.nutrient.potassium_mg_kg:.0f} mg/kg<br>"
            f"pH: {z.nutrient.ph:.2f} | EC: {z.nutrient.ec_ds_m:.2f} dS/m<br>"
            f"Sức khỏe: {z.crop.health_score_pct:.1f}% | Nguy cơ nấm bệnh: {z.crop.disease_risk_pct:.1f}%"
        )

    fig = go.Figure(
        data=go.Heatmap(
            z=z_matrix,
            text=text_matrix,
            customdata=custom_hover,
            texttemplate="%{text}",
            textfont={"size": 11},
            hovertemplate="%{customdata}<extra></extra>",
            colorscale=colorscale,
            xgap=6,
            ygap=6,
            colorbar=dict(title=metric_title, thickness=14),
        )
    )
    fig.update_layout(
        title=dict(text=f"Bản đồ Không gian Nông trại 2D — {metric_title}", font=dict(size=15)),
        xaxis=dict(title="Cột Bản đồ (Tây → Đông)", tickmode="linear", dtick=1),
        yaxis=dict(title="Hàng Bản đồ (Bắc → Nam)", autorange="reversed", tickmode="linear", dtick=1),
        height=390,
        margin=dict(l=20, r=20, t=45, b=20),
        paper_bgcolor="rgb(255,255,255)",
        plot_bgcolor="rgb(248,249,250)",
    )
    return fig


def build_3d_terrain_figure(farm: Farm) -> go.Figure:
    zones = list(farm.zones.values())
    max_r = max(z.row for z in zones) + 1
    max_c = max(z.col for z in zones) + 1

    elev_grid = np.zeros((max_r, max_c))
    moist_grid = np.zeros((max_r, max_c))
    labels = [["" for _ in range(max_c)] for _ in range(max_r)]

    for z in zones:
        elev_grid[z.row, z.col] = z.elevation_m
        moist_grid[z.row, z.col] = z.soil.moisture_pct
        labels[z.row][z.col] = f"{z.zone_id} ({z.crop.crop_type}): Cao {z.elevation_m}m, Ẩm {z.soil.moisture_pct:.1f}%"

    fig = go.Figure(
        data=[
            go.Surface(
                z=elev_grid,
                surfacecolor=moist_grid,
                colorscale="YlGnBu",
                colorbar=dict(title="Độ ẩm (%)", thickness=12),
                text=labels,
                hovertemplate="%{text}<extra></extra>",
            )
        ]
    )
    fig.update_layout(
        title=dict(text="Mô hình Địa hình 3D & Dòng chảy Bề mặt (Topographic Elevation & Moisture)", font=dict(size=15)),
        scene=dict(
            xaxis_title="Cột (Đông-Tây)",
            yaxis_title="Hàng (Bắc-Nam)",
            zaxis_title="Độ cao Địa hình (m)",
            camera=dict(eye=dict(x=1.5, y=1.5, z=1.1)),
        ),
        height=390,
        margin=dict(l=10, r=10, t=45, b=10),
        paper_bgcolor="rgb(255,255,255)",
    )
    return fig


def render_sidebar() -> None:
    farm: Farm = st.session_state.farm
    st.sidebar.markdown("<h2>⚙️ Điều Khiển Mô Phỏng</h2>", unsafe_allow_html=True)

    c1, c2 = st.sidebar.columns(2)
    with c1:
        if st.button("▶️ +1 Bước (10p)", use_container_width=True):
            execute_sim_steps(1, 10)
    with c2:
        if st.button("⏩ +1 Giờ (60p)", use_container_width=True):
            execute_sim_steps(6, 10)

    c3, c4 = st.sidebar.columns(2)
    with c3:
        if st.button("⏭️ +6 Giờ", use_container_width=True):
            execute_sim_steps(36, 10)
    with c4:
        if st.button("📅 +1 Ngày (24h)", use_container_width=True):
            execute_sim_steps(144, 10)

    auto_run = st.sidebar.toggle("🔄 Chạy Tự Động Thời Gian Thực (Live Stream)", value=st.session_state.auto_run)
    st.session_state.auto_run = auto_run
    sim_speed = st.sidebar.slider("Tốc độ cập nhật Live (giây/bước)", 0.3, 3.0, 1.0, 0.1)

    st.sidebar.markdown("<hr>", unsafe_allow_html=True)
    st.sidebar.markdown("<h3>🌦️ Kịch Bản Khí Hậu Thế Giới</h3>", unsafe_allow_html=True)
    scenarios = list_scenarios()
    sc_ids = [s.id for s in scenarios]
    sc_labels = {s.id: f"{s.name} ({s.id})" for s in scenarios}
    cur_idx = sc_ids.index(farm.scenario.id) if farm.scenario.id in sc_ids else 0
    chosen_sc = st.sidebar.selectbox("Chọn kịch bản thời tiết", sc_ids, index=cur_idx, format_func=lambda x: sc_labels[x])
    if st.sidebar.button("🌩️ Áp Dụng Kịch Bản Thời Tiết", use_container_width=True):
        farm.apply_action("set_scenario", {"scenario_id": chosen_sc})
        st.toast(f"Đã chuyển sang kịch bản: {sc_labels[chosen_sc]}", icon="🌦️")

    st.sidebar.markdown("<hr>", unsafe_allow_html=True)
    st.sidebar.markdown("<h3>⚡ Thao Tác Khẩn Cấp Toàn Farm</h3>", unsafe_allow_html=True)
    q1, q2 = st.sidebar.columns(2)
    with q1:
        if st.button("💧 Tưới Nhanh 250L", use_container_width=True):
            farm.apply_action("irrigate", {"liters": 250.0, "method": "drip"}, "ALL")
            execute_sim_steps(1, 10)
    with q2:
        if st.button("⛱️ Che Nắng 65%", use_container_width=True):
            farm.apply_action("set_shade", {"shade_pct": 65.0}, "ALL")
            execute_sim_steps(1, 10)

    q3, q4 = st.sidebar.columns(2)
    with q3:
        if st.button("🏠 Đóng Mái Che Mưa", use_container_width=True):
            farm.apply_action("set_rain_cover", {"rain_cover_pct": 100.0}, "ALL")
            execute_sim_steps(1, 10)
    with q4:
        if st.button("🌱 Bón NPK 20-20-20", use_container_width=True):
            farm.apply_action("fertilize", {"preset": "balanced_npk_20_20_20"}, "ALL")
            execute_sim_steps(1, 10)

    if st.sidebar.button("🔄 Reset Khởi Tạo Lại Trang Trại", use_container_width=True):
        reset_simulation(scenario_id=chosen_sc)
        st.rerun()

    if auto_run:
        time.sleep(sim_speed)
        execute_sim_steps(1, 10)
        st.rerun()


def render_tab_spatial_map(farm: Farm) -> None:
    st.markdown(
        "<div class='g-section-hdr'><span>🗺️ Bản Đồ Số Nông Trại Đa Phân Vùng (Spatial Digital Twin)</span>"
        "<span>Tương tác trực quan theo chuẩn Google Earth Engine / Cloud Monitoring</span></div>",
        unsafe_allow_html=True,
    )

    metric_options = {
        "soil_moisture_pct": ("Độ ẩm Đất (%)", "YlGnBu"),
        "local_air_temp_c": ("Nhiệt độ Vi khí hậu (°C)", "RdYlBu_r"),
        "local_vpd_kpa": ("Áp suất Thâm hụt Hơi nước VPD (kPa)", "YlOrRd"),
        "health_score_pct": ("Chỉ số Sức khỏe Cây trồng (%)", "RdYlGn"),
        "nitrogen_mg_kg": ("Hàm lượng Đạm — Nitrogen (mg/kg)", "Greens"),
        "soil_ph": ("Độ pH Đất", "Spectral"),
        "soil_ec_ds_m": ("Độ dẫn điện / Độ mặn EC (dS/m)", "OrRd"),
        "shade_pct": ("Độ che phủ Lưới cắt nắng (%)", "Blues"),
        "elevation_m": ("Độ cao Địa hình (m)", "Viridis"),
    }

    col_sel, col_zone = st.columns([2, 1])
    with col_sel:
        selected_metric = st.selectbox(
            "Lớp dữ liệu hiển thị trên Bản đồ Nhiệt 2D (Heatmap Layer)",
            list(metric_options.keys()),
            format_func=lambda k: metric_options[k][0],
        )
    with col_zone:
        zone_keys = list(farm.zones.keys())
        selected_zone_id = st.selectbox(
            "Chọn Phân vùng (Zone) để xem chi tiết & điều khiển",
            zone_keys,
            index=zone_keys.index(st.session_state.selected_zone) if st.session_state.selected_zone in zone_keys else 0,
            format_func=lambda zid: f"{zid} — {farm.zones[zid].zone_name} ({farm.zones[zid].crop.crop_type})",
        )
        st.session_state.selected_zone = selected_zone_id

    m_col1, m_col2 = st.columns([3, 2])
    with m_col1:
        title_str, cscale = metric_options[selected_metric]
        st.plotly_chart(build_spatial_heatmap(farm, selected_metric, title_str, cscale), use_container_width=True)
    with m_col2:
        st.plotly_chart(build_3d_terrain_figure(farm), use_container_width=True)

    zones_flat = {zid: z.flat_summary() for zid, z in farm.zones.items()}
    alerts = evaluate_agronomic_alerts(farm.aggregate_metrics(), zones_flat)

    a_col, z_col = st.columns([1, 1])
    with a_col:
        st.markdown("<div class='g-section-hdr'><span>🚨 Cảnh Báo Nông Học & Khuyến Nghị Thao Tác</span></div>", unsafe_allow_html=True)
        if not alerts:
            st.markdown(
                "<div class='g-alert-ok'><b>✅ Toàn bộ các phân vùng đang ở trạng thái sinh lý tối ưu!</b><br>"
                "Độ ẩm đất, VPD, nhiệt độ, pH và EC đều nằm trong ngưỡng an toàn của từng giống cây.</div>",
                unsafe_allow_html=True,
            )
        else:
            for al in alerts[:6]:
                cls = "g-alert-crit" if al["severity"] == "CRITICAL" else "g-alert-warn"
                st.markdown(
                    f"<div class='{cls}'><b>[{al['severity']}] Phân vùng {al['zone']}: {al['title']}</b><br>"
                    f"👉 <i>Khuyến nghị:</i> {al['action']}</div>",
                    unsafe_allow_html=True,
                )

    with z_col:
        z_obj = farm.zones[selected_zone_id]
        prof = CROP_PROFILES.get(z_obj.crop.crop_type)
        s_props = SOIL_HYDRAULIC_TABLE.get(z_obj.soil.soil_type)
        st.markdown(
            f"<div class='g-section-hdr'><span>🔍 Hồ Sơ Chi Tiết Phân Vùng: {z_obj.zone_id} ({z_obj.zone_name})</span></div>",
            unsafe_allow_html=True,
        )
        st.markdown(
            f"<div class='g-card'>"
            f"<b>🌱 Cây trồng:</b> {z_obj.crop.crop_type} ({z_obj.crop.growth_stage}) • Hệ số Kc: {z_obj.crop.kc_current:.2f} • Tích lũy nhiệt GDD: {z_obj.crop.gdd_accumulated:.1f}<br>"
            f"<b>🪨 Nền đất:</b> {z_obj.soil.soil_type} (Bão hòa: {s_props.saturation_pct}%, Field Capacity: {s_props.field_capacity_pct}%, Điểm héo: {s_props.wilting_point_pct}%)<br>"
            f"<b>💧 Thủy văn đất:</b> Độ ẩm hiện tại <b>{z_obj.soil.moisture_pct:.1f}%</b> (Ngưỡng tối ưu: {prof.optimal_moisture_min_pct}–{prof.optimal_moisture_max_pct}%) • Thấm: {z_obj.soil.last_infiltration_mm:.2f}mm • Dòng chảy tràn: {z_obj.soil.last_runoff_out_mm:.2f}mm<br>"
            f"<b>🌡️ Vi khí hậu vùng:</b> Nhiệt độ {z_obj.local_air_temp_c:.1f}°C (Đất: {z_obj.soil.soil_temp_c:.1f}°C) • RH: {z_obj.local_humidity_pct:.1f}% • VPD: {z_obj.local_vpd_kpa:.2f} kPa • PAR: {z_obj.local_par_umol:.0f} µmol/m²/s<br>"
            f"<b>🧪 Dinh dưỡng & Hóa lý:</b> N={z_obj.nutrient.nitrogen_mg_kg:.1f}, P={z_obj.nutrient.phosphorus_mg_kg:.1f}, K={z_obj.nutrient.potassium_mg_kg:.1f} mg/kg • pH={z_obj.nutrient.ph:.2f} (Khả dụng: {z_obj.nutrient.ph_availability_factor*100:.0f}%) • EC={z_obj.nutrient.ec_ds_m:.2f} dS/m<br>"
            f"<b>🛡️ Trạng thái Che chắn & Thiết bị:</b> Lưới che nắng: {z_obj.actuators.shade_pct:.0f}% | Mái che mưa: {z_obj.actuators.rain_cover_pct:.0f}% | Phủ gốc Mulch: {'Bật' if z_obj.actuators.mulch_active else 'Tắt'} | Chắn gió: {'Bật' if z_obj.actuators.windbreak_active else 'Tắt'} | Quạt: {z_obj.actuators.ventilation_fan_pct:.0f}% | Phun sương: {'Bật' if z_obj.actuators.misting_Active else 'Tắt'}"
            f"</div>",
            unsafe_allow_html=True,
        )

    st.markdown("<div class='g-section-hdr'><span>📋 Bảng Tổng Hợp Trạng Thái Toàn Bộ Các Phân Vùng Trên Map</span></div>", unsafe_allow_html=True)
    df_zones = pd.DataFrame(list(zones_flat.values()))
    st.dataframe(df_zones, use_container_width=True, hide_index=True)


def render_tab_actuators(farm: Farm) -> None:
    st.markdown(
        "<div class='g-section-hdr'><span>🎮 Trung Tâm Điều Khiển Thiết Bị Chấp Hành & Vi Khí Hậu (Actuator Control Center)</span>"
        "<span>Điều khiển chính xác từng phân vùng, nhóm cây trồng hoặc toàn trang trại</span></div>",
        unsafe_allow_html=True,
    )

    target_options = ["ALL"] + list(farm.zones.keys()) + ["Tomato", "Strawberry", "Coffee", "Lettuce", "RicePaddy"]
    target_sel = st.selectbox(
        "🎯 Chọn Đối tượng / Phạm vi Áp dụng Lệnh Điều khiển",
        target_options,
        format_func=lambda x: (
            "🌍 TOÀN BỘ NÔNG TRẠI (All Zones)"
            if x == "ALL"
            else (
                f"📍 Phân vùng {x} — {farm.zones[x].zone_name} ({farm.zones[x].crop.crop_type})"
                if x in farm.zones
                else f"🌿 Nhóm cây trồng: Tất cả các ô trồng {x}"
            )
        ),
    )

    col_a, col_b = st.columns(2)

    with col_a:
        st.markdown("<div class='g-card'><h4>💧 1. Quản Lý Tưới Tiêu & Rửa Mặn (Irrigation & Salinity Flushing)</h4>", unsafe_allow_html=True)
        irr_liters = st.slider("Lượng nước tưới mỗi phân vùng (Lít)", 20, 1500, 300, 20)
        irr_method = st.selectbox(
            "Phương thức tưới (Irrigation Delivery Method)",
            list(IRRIGATION_EFFICIENCY.keys()),
            format_func=lambda m: {
                "drip": "💧 Tưới Nhỏ Giọt (Drip — Hiệu suất 92%, không làm ướt lá, ngừa nấm bệnh)",
                "sprinkler": "🚿 Tưới Phun Mưa (Sprinkler — Hiệu suất 78%, làm mát tán lá -1.2°C)",
                "mist": "🌫️ Tưới Phun Sương Cao Áp (Mist — Hạ nhiệt -3.2°C, giảm VPD tức thì)",
                "flood": "🌊 Tưới Ngập (Flood — Dành cho Lúa nước / Bão hòa nhanh)",
                "flushing": "🧪 Tưới Xả Rửa Mặn (Flushing — Hòa tan & đẩy muối EC dư thừa xuống tầng sâu)",
            }[m],
        )
        ic1, ic2, ic3 = st.columns(3)
        with ic1:
            if st.button("💧 Thực Hiện Tưới Ngay", use_container_width=True):
                farm.apply_action("irrigate", {"liters": irr_liters, "method": irr_method}, target_sel)
                execute_sim_steps(1, 10)
                st.rerun()
        with ic2:
            if st.button("🛑 Khóa Van / Dừng Tưới", use_container_width=True):
                farm.apply_action("stop_irrigation", {}, target_sel)
                st.rerun()
        with ic3:
            if st.button("🌊 Xả Rửa Mặn (EC Flush)", use_container_width=True):
                farm.apply_action("flush_salinity", {"flush_mm": 18.0}, target_sel)
                execute_sim_steps(1, 10)
                st.rerun()
        st.markdown("</div>", unsafe_allow_html=True)

        st.markdown("<div class='g-card'><h4>🌬️ 3. Điều Hòa Vi Khí Hậu, Quạt Đối Lưu, Đèn Quang Hợp & CO₂</h4>", unsafe_allow_html=True)
        fan_rpm = st.slider("Tốc độ Quạt Thông Gió / Đối Lưu (% RPM — Giảm ẩm lá & ngừa nấm)", 0, 100, 40, 5)
        led_par = st.slider("Đèn LED Quang Hợp Bổ Sung PAR (µmol/m²/s — Bù sáng ngày âm u/đêm)", 0, 600, 0, 25)
        heater_boost = st.slider("Công suất Sưởi Chống Sương Giá Ban Đêm (+°C)", 0.0, 10.0, 0.0, 0.5)

        mc1, mc2, mc3 = st.columns(3)
        with mc1:
            if st.button("🌀 Cập Nhật Quạt & Đèn LED", use_container_width=True):
                farm.apply_action("set_ventilation", {"fan_pct": fan_rpm}, target_sel)
                farm.apply_action("set_grow_light", {"grow_light_umol": led_par}, target_sel)
                if heater_boost > 0:
                    farm.apply_action("set_heater", {"active": True, "boost_c": heater_boost}, target_sel)
                else:
                    farm.apply_action("set_heater", {"active": False, "boost_c": 0.0}, target_sel)
                execute_sim_steps(1, 10)
                st.rerun()
        with mc2:
            if st.button("🌫️ Bật/Tắt Phun Sương Làm Mát", use_container_width=True):
                cur_mist = next(iter(farm.zones.values())).actuators.misting_Active
                farm.apply_action("set_misting", {"active": not cur_mist}, target_sel)
                execute_sim_steps(1, 10)
                st.rerun()
        with mc3:
            if st.button("🫧 Bơm Bổ Sung CO₂ (820ppm)", use_container_width=True):
                cur_co2 = next(iter(farm.zones.values())).actuators.co2_enrichment_active
                farm.apply_action("set_co2", {"active": not cur_co2}, target_sel)
                execute_sim_steps(1, 10)
                st.rerun()
        st.markdown("</div>", unsafe_allow_html=True)

    with col_b:
        st.markdown("<div class='g-card'><h4>⛱️ 2. Hệ Thống Che Chắn: Lưới Cắt Nắng, Mái Che Mưa, Phủ Gốc & Chắn Gió</h4>", unsafe_allow_html=True)
        shade_val = st.slider("Độ che phủ Lưới Cắt Nắng UV (Shade Net % — Giảm bức xạ & hạ nhiệt)", 0, 90, 35, 5)
        roof_val = st.slider("Độ đóng Mái Che Mưa Di Động (Rain Shelter Roof % — Chặn mưa lớn & rửa trôi)", 0, 100, 0, 10)

        sc1, sc2 = st.columns(2)
        with sc1:
            if st.button("⛱️ Áp Dụng Lưới Che Nắng", use_container_width=True):
                farm.apply_action("set_shade", {"shade_pct": shade_val}, target_sel)
                execute_sim_steps(1, 10)
                st.rerun()
        with sc2:
            if st.button("🏠 Áp Dụng Mái Che Mưa", use_container_width=True):
                farm.apply_action("set_rain_cover", {"rain_cover_pct": roof_val}, target_sel)
                execute_sim_steps(1, 10)
                st.rerun()

        sc3, sc4 = st.columns(2)
        with sc3:
            if st.button("🍂 Bật/Tắt Màng Phủ Gốc (Mulch -55% Bốc hơi)", use_container_width=True):
                cur_m = next(iter(farm.zones.values())).actuators.mulch_active
                farm.apply_action("set_mulch", {"active": not cur_m}, target_sel)
                execute_sim_steps(1, 10)
                st.rerun()
        with sc4:
            if st.button("🛡️ Bật/Tắt Lưới Chắn Gió (Windbreak -55% Gió)", use_container_width=True):
                cur_w = next(iter(farm.zones.values())).actuators.windbreak_active
                farm.apply_action("set_windbreak", {"active": not cur_w}, target_sel)
                execute_sim_steps(1, 10)
                st.rerun()
        st.markdown("</div>", unsafe_allow_html=True)

        st.markdown("<div class='g-card'><h4>🌱 4. Dinh Dưỡng NPK, Cải Tạo pH Đất & Bảo Vệ Thực Vật</h4>", unsafe_allow_html=True)
        fert_preset = st.selectbox(
            "Chọn Công thức Phân bón NPK Chuẩn hoặc Tự phối trộn",
            ["custom"] + list(FERTILIZER_PRESETS.keys()),
            format_func=lambda k: "⚙️ Tự điều chỉnh liều lượng N - P - K" if k == "custom" else f"🧪 {FERTILIZER_PRESETS[k]['name']} (+{FERTILIZER_PRESETS[k]['n']}/{FERTILIZER_PRESETS[k]['p']}/{FERTILIZER_PRESETS[k]['k']} mg/kg)",
        )
        fc1, fc2, fc3 = st.columns(3)
        with fc1:
            n_custom = st.number_input("Đạm N (+mg/kg)", 0.0, 120.0, 18.0, 2.0)
        with fc2:
            p_custom = st.number_input("Lân P (+mg/kg)", 0.0, 100.0, 12.0, 2.0)
        with fc3:
            k_custom = st.number_input("Kali K (+mg/kg)", 0.0, 120.0, 15.0, 2.0)

        pc1, pc2 = st.columns(2)
        with pc1:
            lime_kg = st.slider("Bón Vôi Nông Nghiệp CaCO₃ (Tăng pH đất chua)", 0.0, 5.0, 0.0, 0.5)
        with pc2:
            sulfur_kg = st.slider("Bón Lưu Huỳnh Nguyên Tố (Hạ pH đất kiềm)", 0.0, 5.0, 0.0, 0.5)

        bc1, bc2, bc3 = st.columns(3)
        with bc1:
            if st.button("🌱 Bón Phân NPK Ngay", use_container_width=True):
                if fert_preset == "custom":
                    farm.apply_action("fertilize", {"n": n_custom, "p": p_custom, "k": k_custom}, target_sel)
                else:
                    farm.apply_action("fertilize", {"preset": fert_preset}, target_sel)
                execute_sim_steps(1, 10)
                st.rerun()
        with bc2:
            if st.button("⚖️ Cân Bằng pH Đất", use_container_width=True):
                farm.apply_action("adjust_ph", {"lime_kg": lime_kg, "sulfur_kg": sulfur_kg}, target_sel)
                execute_sim_steps(1, 10)
                st.rerun()
        with bc3:
            if st.button("🦠 Phun Chế Phẩm Ngừa Nấm", use_container_width=True):
                farm.apply_action("apply_fungicide", {}, target_sel)
                execute_sim_steps(1, 10)
                st.rerun()
        st.markdown("</div>", unsafe_allow_html=True)

    ap1, ap2, ap3 = st.columns(3)
    with ap1:
        if st.button("🤖 Bật Autopilot Tự Động Cho Đối Tượng Chọn", use_container_width=True):
            farm.apply_action("set_auto_control", {"enabled": True}, target_sel)
            st.rerun()
    with ap2:
        if st.button("🖐️ Chuyển Sang Điều Khiển Thủ Công Hoàn Toàn", use_container_width=True):
            farm.apply_action("set_auto_control", {"enabled": False}, target_sel)
            st.rerun()
    with ap3:
        if st.button("🚰 Bơm Thêm 10,000L Vào Hồ Chứa Trung Tâm", use_container_width=True):
            farm.apply_action("refill_reservoir", {"liters": 10000.0}, "ALL")
            st.rerun()


def render_tab_charts(farm: Farm, repo: Repository) -> None:
    st.markdown(
        "<div class='g-section-hdr'><span>📈 Đồ Thị Chuỗi Thời Gian & Phân Tích Động Học Nông Trại</span>"
        "<span>Theo dõi quan hệ Nhân – Quả giữa Bức xạ, Nhiệt độ, Tưới tiêu, Độ ẩm đất và Dinh dưỡng</span></div>",
        unsafe_allow_html=True,
    )

    records = list(repo.all())
    if not records:
        st.info("Chưa có dữ liệu lịch sử.")
        return

    df = pd.DataFrame(records)

    fig_main = make_subplots(
        rows=2,
        cols=2,
        subplot_titles=(
            "1. Chu kỳ Nhiệt độ Không khí, Đất (°C) & Độ ẩm KK (%)",
            "2. Cân bằng Độ ẩm Đất TB (%), Lượng mưa (mm) & Bốc thoát hơi ET₀",
            "3. Bức xạ Quang hợp PAR (µmol/m²/s) & Thâm hụt Áp suất Hơi VPD (kPa)",
            "4. Động học Dinh dưỡng Đa lượng N - P - K (mg/kg) & Độ dẫn EC",
        ),
        specs=[[{"secondary_y": True}, {"secondary_y": True}], [{"secondary_y": True}, {"secondary_y": True}]],
        vertical_spacing=0.14,
        horizontal_spacing=0.08,
    )

    fig_main.add_trace(
        go.Scatter(x=df["timestamp"], y=df["air_temp_c"], name="Nhiệt độ KK (°C)", line=dict(color="rgb(217, 48, 37)", width=2.2)),
        row=1, col=1, secondary_y=False,
    )
    fig_main.add_trace(
        go.Scatter(x=df["timestamp"], y=df["avg_soil_temp_c"], name="Nhiệt độ Đất (°C)", line=dict(color="rgb(249, 171, 0)", width=2, dash="dot")),
        row=1, col=1, secondary_y=False,
    )
    fig_main.add_trace(
        go.Scatter(x=df["timestamp"], y=df["humidity_pct"], name="Độ ẩm KK (%)", line=dict(color="rgb(26, 115, 232)", width=1.8)),
        row=1, col=1, secondary_y=True,
    )

    fig_main.add_trace(
        go.Scatter(x=df["timestamp"], y=df["avg_soil_moisture_pct"], name="Độ ẩm Đất TB (%)", fill="tozeroy", line=dict(color="rgb(30, 142, 62)", width=2.4)),
        row=1, col=2, secondary_y=False,
    )
    fig_main.add_trace(
        go.Bar(x=df["timestamp"], y=df["rainfall_mm"], name="Lượng mưa (mm)", marker_color="rgba(26, 115, 232, 0.55)"),
        row=1, col=2, secondary_y=True,
    )

    fig_main.add_trace(
        go.Scatter(x=df["timestamp"], y=df["solar_par_umol"], name="Bức xạ PAR (µmol)", fill="tozeroy", line=dict(color="rgb(249, 171, 0)", width=2)),
        row=2, col=1, secondary_y=False,
    )
    fig_main.add_trace(
        go.Scatter(x=df["timestamp"], y=df["vpd_kpa"], name="VPD (kPa)", line=dict(color="rgb(147, 52, 230)", width=2.2)),
        row=2, col=1, secondary_y=True,
    )

    fig_main.add_trace(
        go.Scatter(x=df["timestamp"], y=df["avg_nitrogen_mg_kg"], name="Nitrogen N", line=dict(color="rgb(30, 142, 62)", width=2)),
        row=2, col=2, secondary_y=False,
    )
    fig_main.add_trace(
        go.Scatter(x=df["timestamp"], y=df["avg_phosphorus_mg_kg"], name="Phosphorus P", line=dict(color="rgb(26, 115, 232)", width=2)),
        row=2, col=2, secondary_y=False,
    )
    fig_main.add_trace(
        go.Scatter(x=df["timestamp"], y=df["avg_potassium_mg_kg"], name="Potassium K", line=dict(color="rgb(249, 171, 0)", width=2)),
        row=2, col=2, secondary_y=False,
    )
    fig_main.add_trace(
        go.Scatter(x=df["timestamp"], y=df["avg_soil_ec_ds_m"], name="Độ mặn EC (dS/m)", line=dict(color="rgb(217, 48, 37)", width=1.8, dash="dash")),
        row=2, col=2, secondary_y=True,
    )

    fig_main.update_layout(
        height=640,
        template="plotly_white",
        margin=dict(l=20, r=20, t=45, b=20),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="center", x=0.5),
    )
    st.plotly_chart(fig_main, use_container_width=True)

    st.markdown("<div class='g-section-hdr'><span>📊 So Sánh Đa Phân Vùng (Multi-Zone Time-Series Comparison)</span></div>", unsafe_allow_html=True)
    z_hist: Dict[str, List[dict]] = st.session_state.zone_history
    metric_compare = st.selectbox(
        "Chọn tham số cần so sánh giữa các Phân vùng (Zones)",
        [
            ("soil_moisture_pct", "Độ ẩm Đất từng Phân vùng (%)"),
            ("local_air_temp_c", "Nhiệt độ Vi khí hậu từng Phân vùng (°C)"),
            ("local_vpd_kpa", "Thâm hụt Áp suất Hơi VPD từng Phân vùng (kPa)"),
            ("health_score_pct", "Chỉ số Sức khỏe Cây trồng từng Phân vùng (%)"),
            ("nitrogen_mg_kg", "Hàm lượng Đạm N từng Phân vùng (mg/kg)"),
            ("soil_ph", "Độ pH Đất từng Phân vùng"),
            ("disease_risk_pct", "Nguy cơ Nấm bệnh từng Phân vùng (%)"),
        ],
        format_func=lambda x: x[1],
    )

    fig_zones = go.Figure()
    for zid, rows in z_hist.items():
        if rows:
            zdf = pd.DataFrame(rows)
            fig_zones.add_trace(
                go.Scatter(
                    x=zdf["timestamp"],
                    y=zdf[metric_compare[0]],
                    mode="lines",
                    name=f"{zid} ({farm.zones[zid].crop.crop_type})",
                )
            )
    fig_zones.update_layout(
        title=metric_compare[1],
        template="plotly_white",
        height=360,
        margin=dict(l=20, r=20, t=40, b=20),
    )
    st.plotly_chart(fig_zones, use_container_width=True)


def render_tab_adaptive_sampling_and_faas(farm: Farm, sensors: AdaptiveSensorSuite, mqtt_client: MQTTClient) -> None:
    st.markdown(
        "<div class='g-section-hdr'><span>📡 Chiến Lược Lấy Mẫu Cảm Biến Thích Nghi (10 Phút Buổi Sáng / Dài Hơn Về Tối) & Kinh Tế FaaS</span>"
        "<span>Tối ưu hóa Năng lượng Node IoT, Băng thông MQTT và Chi phí Serverless Cloud (Knative / Cloud Functions)</span></div>",
        unsafe_allow_html=True,
    )

    c_pol, c_fault = st.columns(2)
    with c_pol:
        st.markdown("<div class='g-card'><h4>⏱️ Cấu Hình Chu Kỳ Lấy Mẫu Cảm Biến Thích Nghi (Adaptive Diurnal Sampling)</h4>", unsafe_allow_html=True)
        mode_sel = st.radio(
            "Chế độ Lập lịch Lấy mẫu Sensor",
            ["adaptive_diurnal", "fixed_10min"],
            index=0 if farm.sampling_policy.mode == "adaptive_diurnal" else 1,
            format_func=lambda m: (
                "🌗 Thích nghi Ngày/Đêm (Sáng 06h–18h: 10 phút | Chiều tối 18h–22h: 30 phút | Đêm 22h–06h: 60 phút)"
                if m == "adaptive_diurnal"
                else "⏱️ Cố định 10 phút suốt 24/24 (Baseline tiêu chuẩn)"
            ),
        )
        m_int = st.slider("Chu kỳ lấy mẫu Buổi Sáng & Ban Ngày (06:00 – 18:00) [phút]", 5, 30, farm.sampling_policy.morning_day_interval_minutes, 5)
        e_int = st.slider("Chu kỳ lấy mẫu Buổi Tối Sớm (18:00 – 22:00) [phút]", 15, 60, farm.sampling_policy.evening_interval_minutes, 5)
        n_int = st.slider("Chu kỳ lấy mẫu Ban Đêm (22:00 – 06:00) [phút]", 20, 120, farm.sampling_policy.night_interval_minutes, 10)

        if st.button("💾 Cập Nhật Chính Sách Lấy Mẫu Sensor", use_container_width=True):
            farm.sampling_policy.mode = mode_sel
            farm.sampling_policy.morning_day_interval_minutes = m_int
            farm.sampling_policy.evening_interval_minutes = e_int
            farm.sampling_policy.night_interval_minutes = n_int
            st.toast("Đã cập nhật lịch lấy mẫu cảm biến thích nghi!", icon="📡")
        st.markdown("</div>", unsafe_allow_html=True)

    with c_fault:
        st.markdown("<div class='g-card'><h4>⚡ Giả Lập Suy Biến Cảm Biến & Lỗi Mạng IoT (Fault Injection / Chaos Testing)</h4>", unsafe_allow_html=True)
        noise_mult = st.slider("Hệ số khuếch đại Nhiễu Gaussian (σ Multiplier)", 0.0, 5.0, sensors.fault_config.noise_multiplier, 0.2)
        miss_prob = st.slider("Xác suất Mất gói tin / Sensor Offline (%)", 0, 40, int(sensors.fault_config.missing_prob * 100), 2)
        stuck_prob = st.slider("Xác suất Lỗi kẹt giá trị (Stuck-at Value Fault %)", 0, 30, int(sensors.fault_config.stuck_prob * 100), 2)
        drift_rate = st.slider("Độ trôi chuẩn cảm biến theo thời gian (Calibration Drift / giờ)", -0.5, 0.5, sensors.fault_config.drift_per_hour, 0.05)

        if st.button("🧪 Áp Dụng Cấu Hình Nhiễu & Lỗi Cảm Biến", use_container_width=True):
            sensors.fault_config = SensorFaultConfig(
                noise_multiplier=noise_mult,
                missing_prob=miss_prob / 100.0,
                stuck_prob=stuck_prob / 100.0,
                drift_per_hour=drift_rate,
            )
            execute_sim_steps(1, 10)
            st.rerun()
        st.markdown("</div>", unsafe_allow_html=True)

    econ = compute_adaptive_sampling_economics(
        num_zones=len(farm.zones),
        morning_interval_min=farm.sampling_policy.morning_day_interval_minutes,
        evening_interval_min=farm.sampling_policy.evening_interval_minutes,
        night_interval_min=farm.sampling_policy.night_interval_minutes,
    )

    hours_24 = list(range(24))
    intervals_by_hour = [farm.sampling_policy.get_interval_minutes(h)[0] for h in hours_24]
    samples_per_hr = [60.0 / iv for iv in intervals_by_hour]

    ch1, ch2 = st.columns(2)
    with ch1:
        fig_sched = go.Figure()
        fig_sched.add_trace(
            go.Bar(
                x=[f"{h:02d}:00" for h in hours_24],
                y=samples_per_hr,
                name="Số lần lấy mẫu / giờ (Adaptive)",
                marker_color=[
                    "rgb(26, 115, 232)" if 6 <= h < 18 else ("rgb(249, 171, 0)" if 18 <= h < 22 else "rgb(147, 52, 230)")
                    for h in hours_24
                ],
            )
        )
        fig_sched.add_trace(
            go.Scatter(
                x=[f"{h:02d}:00" for h in hours_24],
                y=[6.0] * 24,
                name="Cố định 10 phút/lần (6 mẫu/giờ)",
                line=dict(color="rgb(217, 48, 37)", dash="dash", width=2),
            )
        )
        fig_sched.update_layout(
            title="Biểu đồ Tần suất Lấy mẫu Cảm biến theo Giờ trong Ngày (Sáng 10p vs Tối 30–60p)",
            xaxis_title="Giờ trong ngày",
            yaxis_title="Số lần lấy mẫu / giờ / phân vùng",
            template="plotly_white",
            height=350,
            margin=dict(l=20, r=20, t=45, b=20),
        )
        st.plotly_chart(fig_sched, use_container_width=True)

    with ch2:
        fig_cost = go.Figure(
            data=[
                go.Bar(
                    x=["FaaS Adaptive\n(Sáng 10p/Tối 30-60p)", "FaaS Fixed 10p\n(Suốt 24/24)", "Always-On IaaS Pod\n(1 vCPU, 2GB RAM)", "FaaS Continuous 1s\n(Sai kiến trúc 24/7)"],
                    y=[
                        max(econ["faas_adaptive_monthly_usd"], 0.001),
                        max(econ["faas_fixed_10m_monthly_usd"], 0.0015),
                        econ["iaas_always_on_pod_monthly_usd"],
                        econ["faas_continuous_1s_monthly_usd"],
                    ],
                    text=[
                        f"${econ['faas_adaptive_monthly_usd']:.4f}/tháng",
                        f"${econ['faas_fixed_10m_monthly_usd']:.4f}/tháng",
                        f"${econ['iaas_always_on_pod_monthly_usd']:.2f}/tháng",
                        f"${econ['faas_continuous_1s_monthly_usd']:.1f}/tháng",
                    ],
                    textposition="auto",
                    marker_color=["rgb(30, 142, 62)", "rgb(26, 115, 232)", "rgb(249, 171, 0)", "rgb(217, 48, 37)"],
                )
            ]
        )
        fig_cost.update_layout(
            title="So sánh Chi phí Cloud Hàng tháng (Log Scale — Kết nối Seminar Knative FaaS)",
            yaxis_type="log",
            yaxis_title="Chi phí USD / tháng (Log Scale)",
            template="plotly_white",
            height=350,
            margin=dict(l=20, r=20, t=45, b=20),
        )
        st.plotly_chart(fig_cost, use_container_width=True)

    st.markdown(
        f"<div class='g-card'>"
        f"<b>💡 Phân tích Hiệu quả Lấy mẫu Thích nghi & Điện toán Serverless (FaaS):</b><br>"
        f"• <b>Buổi sáng & Ban ngày (06:00 – 18:00):</b> Lấy mẫu mỗi <b>{farm.sampling_policy.morning_day_interval_minutes} phút</b> ({econ['morning_samples_per_day']} mẫu) vì bức xạ mặt trời PAR, nhiệt độ và tốc độ thoát hơi nước ET₀ biến thiên nhanh.<br>"
        f"• <b>Buổi tối & Ban đêm (18:00 – 06:00):</b> Giãn chu kỳ lấy mẫu lên <b>{farm.sampling_policy.evening_interval_minutes}–{farm.sampling_policy.night_interval_minutes} phút</b> ({econ['evening_samples_per_day'] + econ['night_samples_per_day']} mẫu) khi cây ngừng quang hợp và độ ẩm đất giảm rất chậm.<br>"
        f"• <b>Kết quả:</b> Giảm từ <b>{econ['fixed_10m_samples_per_zone_day']} mẫu/ngày</b> xuống <b>{econ['adaptive_samples_per_zone_day']} mẫu/ngày</b> trên mỗi vùng, tiết kiệm <b>{econ['bandwidth_and_battery_saved_pct']}%</b> năng lượng pin cảm biến, băng thông MQTT và số lần gọi hàm Cloud Function/Knative!"
        f"</div>",
        unsafe_allow_html=True,
    )

    if st.session_state.sensor_history:
        latest_s = st.session_state.sensor_history[-1]
        st.markdown(
            f"<div class='g-section-hdr'><span>📨 Bảng Gói Tin Cảm Biến (Sensor Telemetry) Mới Nhất — Tỷ lệ Giao Gói Tin: {latest_s['packet_delivery_ratio_pct']}%</span></div>",
            unsafe_allow_html=True,
        )
        rows_s = []
        for ch_name, r_dict in latest_s["weather_station"].items():
            rows_s.append(r_dict)
        sel_z = st.session_state.selected_zone
        if sel_z in latest_s["zones"]:
            for ch_name, r_dict in latest_s["zones"][sel_z].items():
                rows_s.append(r_dict)
        st.dataframe(pd.DataFrame(rows_s), use_container_width=True, hide_index=True)


def render_tab_map_studio(farm: Farm) -> None:
    st.markdown(
        "<div class='g-section-hdr'><span>🧩 Studio Thiết Kế Bản Đồ Nông Trại & Nhập/Xuất Bảng Thông Số .CSV</span>"
        "<span>Tạo Map bằng Giao diện Trực quan, Chỉnh sửa Bảng hoặc Tải lên File .CSV theo Quy chuẩn</span></div>",
        unsafe_allow_html=True,
    )

    col_preset, col_gen = st.columns(2)
    with col_preset:
        st.markdown("<div class='g-card'><h4>📂 Cách 1: Chọn Bản Đồ Mẫu Có Sẵn hoặc Tải Lên File .CSV Của Bạn</h4>", unsafe_allow_html=True)
        preset_map_choice = st.selectbox(
            "Chọn Bản đồ Mẫu trong thư mục config/maps/",
            [
                ("default_farm_map.csv", "1. Nông trại Sinh thái Đa canh (3x3 — 9 Phân vùng, độ cao 14.5m → 7.0m)"),
                ("highland_terraced_farm.csv", "2. Nông trại Ruộng bậc thang Cao nguyên Đà Lạt (3x3 — Độ dốc lớn 26m → 8.5m)"),
                ("greenhouse_hydro_farm.csv", "3. Tổ hợp Nhà kính Thông minh Công nghệ cao (2x4 — 8 Khoang khép kín)"),
            ],
            format_func=lambda x: x[1],
        )
        if st.button("🗺️ Nạp Bản Đồ Mẫu Đã Chọn", use_container_width=True):
            specs = load_map_from_csv(ROOT_DIR / "config" / "maps" / preset_map_choice[0])
            reset_simulation(map_specs=specs, scenario_id=farm.scenario.id)
            st.toast(f"Đã nạp bản đồ: {preset_map_choice[1]}", icon="🗺️")
            st.rerun()

        uploaded_csv = st.file_uploader("📤 Tải lên bảng thông số .CSV do bạn thiết kế", type=["csv"])
        if uploaded_csv is not None:
            csv_str = uploaded_csv.getvalue().decode("utf-8")
            parsed_specs, parse_Warnings = parse_map_csv_text(csv_str)
            if parse_Warnings:
                for w in parse_Warnings:
                    st.warning(w)
            if parsed_specs:
                st.success(f"Đã kiểm tra hợp lệ {len(parsed_specs)} phân vùng từ file CSV!")
                if st.button("✅ Áp Dụng File CSV Này Để Tạo Map Nông Trại", use_container_width=True):
                    reset_simulation(map_specs=parsed_specs, scenario_id=farm.scenario.id)
                    st.rerun()

        current_csv_text = farm.export_map_csv()
        st.download_button(
            label="📥 Tải Xuống File .CSV Bản Đồ Hiện Tại (Làm Mẫu / Chỉnh Sửa Bằng Excel)",
            data=current_csv_text,
            file_name="virtual_farm_map_template.csv",
            mime="text/csv",
            use_container_width=True,
        )
        st.markdown("</div>", unsafe_allow_html=True)

    with col_gen:
        st.markdown("<div class='g-card'><h4>🛠️ Cách 2: Trình Tạo Lưới Bản Đồ Tự Động (Grid Map Generator)</h4>", unsafe_allow_html=True)
        g_r, g_c = st.columns(2)
        with g_r:
            rows_in = st.number_input("Số hàng phân vùng (Rows)", 1, 6, 3)
            crop_in = st.selectbox("Giống cây trồng mặc định", ["Diverse"] + list(CROP_PROFILES.keys()))
            elev_in = st.number_input("Độ cao đỉnh đồi Hàng 0 (m)", 2.0, 500.0, 15.0, 1.0)
        with g_c:
            cols_in = st.number_input("Số cột phân vùng (Cols)", 1, 6, 3)
            soil_in = st.selectbox("Loại đất mặc định", ["diverse"] + list(SOIL_HYDRAULIC_TABLE.keys()))
            drop_in = st.number_input("Độ chênh cao mỗi hàng (m — Tạo dòng chảy)", 0.0, 20.0, 2.5, 0.5)

        if st.button("✨ Khởi Tạo Lưới Bản Đồ Mới Theo Thông Số Trên", use_container_width=True):
            new_specs = generate_custom_grid_map(
                rows=int(rows_in),
                cols=int(cols_in),
                default_crop=crop_in,
                default_soil=soil_in,
                top_elevation_m=float(elev_in),
                elevation_drop_per_row=float(drop_in),
            )
            reset_simulation(map_specs=new_specs, scenario_id=farm.scenario.id)
            st.rerun()
        st.markdown("</div>", unsafe_allow_html=True)

    st.markdown(
        "<div class='g-section-hdr'><span>✏️ Cách 3: Chỉnh Sửa Trực Tiếp Bảng Thông Số Map Ngay Trên Giao Diện Web</span>"
        "<span>Bạn có thể sửa từng ô, thêm hàng phân vùng mới hoặc xóa hàng rồi bấm Cập nhật Map</span></div>",
        unsafe_allow_html=True,
    )
    current_specs_df = pd.DataFrame([s.to_dict() for s in farm.export_current_map_Specs()])
    edited_df = st.data_editor(
        current_specs_df,
        num_rows="dynamic",
        use_container_width=True,
        column_config={
            "crop_type": st.column_config.SelectboxColumn("crop_type", options=list(CROP_PROFILES.keys()), required=True),
            "soil_type": st.column_config.SelectboxColumn("soil_type", options=list(SOIL_HYDRAULIC_TABLE.keys()), required=True),
            "irrigation_method": st.column_config.SelectboxColumn("irrigation_method", options=list(IRRIGATION_EFFICIENCY.keys()), required=True),
        },
    )
    if st.button("🚀 Áp Dụng Bảng Chỉnh Sửa Trực Tiếp Lên Bản Đồ Nông Trại", use_container_width=True):
        csv_buf = edited_df.to_csv(index=False)
        specs_from_editor, errs = parse_map_csv_text(csv_buf)
        if specs_from_editor:
            reset_simulation(map_specs=specs_from_editor, scenario_id=farm.scenario.id)
            st.toast("Đã cập nhật bản đồ từ bảng chỉnh sửa trực tiếp!", icon="✅")
            st.rerun()
        else:
            st.error(f"Lỗi dữ liệu bảng: {errs}")

    st.markdown(
        "<div class='g-section-hdr'><span>📖 Quy Chuẩn Bảng Thông Số .CSV Tạo Map (CSV Schema Specification)</span></div>",
        unsafe_allow_html=True,
    )
    st.dataframe(pd.DataFrame(MAP_CSV_SCHEMA_SPEC), use_container_width=True, hide_index=True)


def render_tab_scenarios_and_logs(farm: Farm, repo: Repository, mqtt_client: MQTTClient) -> None:
    st.markdown(
        "<div class='g-section-hdr'><span>🧪 Phòng Thí Nghiệm So Sánh Kịch Bản, Nhật Ký Sự Kiện & Xuất Dữ Liệu</span></div>",
        unsafe_allow_html=True,
    )

    if st.button("🔬 Chạy Thực Nghiệm Đối Chứng 4 Kịch Bản Khí Hậu (Normal vs Drought vs Heavy Rain vs Heat Wave — 24 Giờ)"):
        comp_rows = []
        for sc_key in ["normal", "drought", "heavy_rain", "heat_wave"]:
            sc_obj = load_scenario(sc_key, ROOT_DIR / "config")
            test_farm = Farm(scenario=sc_obj, zone_specs=farm.export_current_map_Specs(), seed=42)
            for z in test_farm.zones.values():
                z.actuators.auto_control_enabled = False
            for _ in range(144):
                test_farm.step(dt_minutes=10)
            agg_f = test_farm.aggregate_metrics()
            comp_rows.append({
                "Kịch bản": sc_obj.name,
                "Nhiệt độ cuối (°C)": agg_f["air_temp_c"],
                "Độ ẩm đất TB cuối (%)": agg_f["avg_soil_moisture_pct"],
                "VPD cuối (kPa)": agg_f["vpd_kpa"],
                "Đạm N còn lại (mg/kg)": agg_f["avg_nitrogen_mg_kg"],
                "Sức khỏe Cây TB (%)": agg_f["avg_crop_health_pct"],
                "Nguy cơ Bệnh TB (%)": agg_f["avg_disease_risk_pct"],
                "Số mẫu Sensor đã lấy": agg_f["samples_taken"],
                "Số mẫu Tiết kiệm ban đêm": agg_f["samples_saved"],
            })
        st.dataframe(pd.DataFrame(comp_rows), use_container_width=True, hide_index=True)

    c_log, c_mqtt = st.columns(2)
    with c_log:
        st.markdown("<div class='g-section-hdr'><span>📜 Nhật Ký Sự Kiện & Lệnh Điều Khiển (Event Audit Log)</span></div>", unsafe_allow_html=True)
        if farm.event_log:
            st.dataframe(pd.DataFrame(list(reversed(farm.event_log[-40:]))), use_container_width=True, hide_index=True)
    with c_mqtt:
        st.markdown("<div class='g-section-hdr'><span>📡 Khung Truyền Thông MQTT Gần Nhất (Broker Frames)</span></div>", unsafe_allow_html=True)
        if mqtt_client.recent_frames:
            st.dataframe(pd.DataFrame(list(reversed(mqtt_client.recent_frames[-40:]))), use_container_width=True, hide_index=True)

    csv_export = repo.to_csv_text()
    st.download_button(
        label="📥 Tải Xuống Toàn Bộ Chuỗi Thời Gian Telemetry (.CSV)",
        data=csv_export,
        file_name="virtual_farm_telemetry_history.csv",
        mime="text/csv",
        use_container_width=True,
    )


def run_dashboard() -> None:
    st.set_page_config(
        page_title="Virtual Farm Lab — Smart Agro Cloud Twin",
        page_icon="🌱",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    st.markdown(GOOGLE_CSS, unsafe_allow_html=True)
    init_session_state()

    farm: Farm = st.session_state.farm
    sensors: AdaptiveSensorSuite = st.session_state.sensors
    mqtt_client: MQTTClient = st.session_state.mqtt
    repo: Repository = st.session_state.repo

    render_top_bar(farm, mqtt_client)
    render_kpi_strip(farm)
    render_sidebar()

    tabs = st.tabs([
        "🗺️ 1. Bản Đồ 2D/3D & Giám Sát Vùng",
        "🎮 2. Điều Khiển Tưới, Che Nắng & Vi Khí Hậu",
        "📈 3. Đồ Thị Thời Gian Thực & Phân Tích",
        "📡 4. Lấy Mẫu Sensor (10p Sáng / Tối Dài) & FaaS",
        "🧩 5. Tạo Map & Quy Chuẩn File .CSV",
        "🧪 6. So Sánh Kịch Bản & Xuất Dữ Liệu",
    ])

    with tabs[0]:
        render_tab_spatial_map(farm)
    with tabs[1]:
        render_tab_actuators(farm)
    with tabs[2]:
        render_tab_charts(farm, repo)
    with tabs[3]:
        render_tab_adaptive_sampling_and_faas(farm, sensors, mqtt_client)
    with tabs[4]:
        render_tab_map_studio(farm)
    with tabs[5]:
        render_tab_scenarios_and_logs(farm, repo, mqtt_client)


if __name__ == "__main__":
    run_dashboard()
