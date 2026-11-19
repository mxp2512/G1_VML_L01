from __future__ import annotations
import sys
from pathlib import Path
from typing import Dict, List, Any

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from simulation import (
    Farm,
    ZoneSpec,
    FERTILIZER_PRESETS,
    CROP_PROFILES,
    SOIL_HYDRAULIC_TABLE,
    IRRIGATION_EFFICIENCY,
    load_scenario,
    parse_map_csv_text,
    load_map_from_csv,
    generate_default_zones,
    generate_custom_grid_map,
)
from sensors import AdaptiveSensorSuite
from communication import MQTTClient
from storage import Repository
from analytics import (
    compute_adaptive_sampling_economics,
)

# Cấu hình biến môi trường kết nối MQTT (sẵn sàng cho Docker/K8s sau này)
MQTT_HOST = os.getenv("MQTT_BROKER_HOST", "localhost")
MQTT_PORT = int(os.getenv("MQTT_BROKER_PORT", 1883))
CONTROL_TOPIC = "farm/actuators/control"

SCENARIO_CATALOG: Dict[str, Dict[str, Dict[str, str]]] = {
    "normal": {
        "en": {
            "title": "Temperate Highland Baseline",
            "region": "Central Highlands / Da Lat Plateau, Vietnam",
            "climate": "Mild daytime warmth around 22-27°C, cool nights around 16-18°C, moderate 65-75% humidity, and gentle afternoon breeze.",
            "impact": "Ideal baseline for vegetables, strawberries, and Arabica coffee. Evapotranspiration is balanced and crop stress remains low.",
        },
        "vi": {
            "title": "Khí hậu Cao nguyên Ôn hòa",
            "region": "Tây Nguyên / Cao nguyên Đà Lạt, Việt Nam",
            "climate": "Ban ngày ấm dịu 22-27°C, ban đêm mát 16-18°C, độ ẩm trung bình 65-75%, gió nhẹ vào buổi chiều.",
            "impact": "Môi trường chuẩn lý tưởng cho rau ăn lá, dâu tây và cà phê. Tốc độ thoát hơi nước cân bằng, cây sinh trưởng ổn định.",
        },
    },
    "drought": {
        "en": {
            "title": "Prolonged Dry Season",
            "region": "South-Central Coast / Ninh Thuan - Binh Thuan",
            "climate": "Intense sunshine, zero rainfall, low relative humidity around 35-45%, and warm dry winds.",
            "impact": "Soil moisture drops rapidly below the wilting point. Requires drip irrigation, surface mulch, and shade net deployment.",
        },
        "vi": {
            "title": "Mùa Khô Hạn Kéo Dài",
            "region": "Nam Trung Bộ / Ninh Thuận - Bình Thuận",
            "climate": "Nắng gắt kéo dài, hoàn toàn không mưa, độ ẩm không khí thấp 35-45% kèm gió khô nóng.",
            "impact": "Độ ẩm đất tụt nhanh xuống dưới điểm héo. Cần tưới nhỏ giọt định kỳ, phủ rơm giữ ẩm và kéo lưới che nắng.",
        },
    },
    "heavy_rain": {
        "en": {
            "title": "Tropical Monsoon Downpour",
            "region": "Mekong Delta & Central Coastal Plains",
            "climate": "Thick cloud cover, continuous heavy rainfall, near-saturated 88-98% humidity, and slightly acidic rainwater.",
            "impact": "Causes surface runoff from high to low plots, washes away soil nitrogen, and triggers fungal leaf disease. Close rain covers and run fans.",
        },
        "vi": {
            "title": "Mưa Lớn Nhiệt Đới Gió Mùa",
            "region": "Đồng bằng Sông Cửu Long & Duyên hải Miền Trung",
            "climate": "Mây dày đặc, mưa lớn liên tục, độ ẩm bão hòa 88-98% và nước mưa có tính axit nhẹ.",
            "impact": "Gây chảy tràn bề mặt từ vùng cao xuống vùng thấp, rửa trôi phân đạm và bùng phát nấm lá. Cần đóng mái che mưa và bật quạt thông gió.",
        },
    },
    "heat_wave": {
        "en": {
            "title": "Extreme Summer Heatwave",
            "region": "North-Central Foehn Wind Zone / Nghe An - Ha Tinh",
            "climate": "Peak afternoon temperatures reaching 36-40°C, extreme solar radiation, and high atmospheric water demand.",
            "impact": "Plants close stomata to survive, halting growth and burning leaf edges. Activate shade nets, misting, and supplemental irrigation.",
        },
        "vi": {
            "title": "Đợt Nắng Nóng Gió Lào Cực Đoan",
            "region": "Bắc Trung Bộ / Nghệ An - Hà Tĩnh",
            "climate": "Nhiệt độ buổi trưa vọt lên 36-40°C, bức xạ mặt trời gay gắt, không khí hút nước cực mạnh từ tán lá.",
            "impact": "Cây đóng khí khổng tự vệ làm ngừng quang hợp và cháy mép lá. Cần kéo lưới che nắng, bật phun sương hạ nhiệt và tưới bù ẩm.",
        },
    },
    "cold_snap": {
        "en": {
            "title": "Mountain Winter Cold Snap",
            "region": "Northern High Mountains / Sa Pa - Mau Son",
            "climate": "Sharp temperature drop to 6-11°C, overcast sky, low light intensity, and cold night air.",
            "impact": "Slows down plant metabolism and root nutrient uptake. Turn on greenhouse heaters and supplemental grow lights.",
        },
        "vi": {
            "title": "Đợt Rét Đậm Vùng Núi Cao",
            "region": "Vùng núi cao Phía Bắc / Sa Pa - Mẫu Sơn",
            "climate": "Nhiệt độ hạ sâu xuống 6-11°C, trời âm u thiếu nắng, sương lạnh vào ban đêm.",
            "impact": "Làm đình trệ quá trình trao đổi chất và hút dinh dưỡng của rễ. Cần bật máy sưởi ấm và đèn quang hợp nhân tạo.",
        },
    },
    "sensor_fault_storm": {
        "en": {
            "title": "Severe Weather with Sensor Interference",
            "region": "Exposed Highland Valley During Squall Line",
            "climate": "Erratic wind gusts, intermittent rain showers, and electrical interference affecting field sensors.",
            "impact": "Tests how the farm monitoring system handles noisy, stuck, or temporarily disconnected sensors.",
        },
        "vi": {
            "title": "Thời Tiết Bất Thường Gây Nhiễu Cảm Biến",
            "region": "Thung lũng Đồi núi Khi Có Giông Lốc",
            "climate": "Gió giật thất thường, mưa rào ngắt quãng kèm nhiễu điện từ tác động lên thiết bị đo ngoài đồng.",
            "impact": "Dùng để kiểm tra độ ổn định của hệ thống khi cảm biến bị nhiễu tín hiệu, kẹt số đo hoặc mất kết nối tạm thời.",
        },
    },
}


EMBER_DARK_CSS = (
    "<style>"
    "@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500;600&display=swap');"
    ":root {"
    "  --bg-main: rgb(13, 14, 17);"
    "  --bg-sidebar: rgb(17, 18, 22);"
    "  --bg-card: rgb(21, 23, 28);"
    "  --bg-input: rgb(25, 27, 34);"
    "  --border-subtle: rgb(36, 39, 48);"
    "  --text-primary: rgb(244, 245, 247);"
    "  --text-secondary: rgb(160, 168, 182);"
    "  --text-muted: rgb(110, 118, 132);"
    "  --accent-blue: rgb(59, 130, 246);"
    "  --accent-green: rgb(16, 185, 129);"
    "  --accent-amber: rgb(245, 158, 11);"
    "  --accent-rose: rgb(244, 63, 94);"
    "}"
    "html, body, .stApp, [data-testid='stAppViewContainer'], [data-testid='stMain'] {"
    "  background-color: var(--bg-main) !important;"
    "  color: var(--text-primary) !important;"
    "  font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif !important;"
    "}"
    "[data-testid='stHeader'] {"
    "  background-color: rgba(13, 14, 17, 0.88) !important;"
    "  backdrop-filter: blur(8px) !important;"
    "  border-bottom: 1px solid var(--border-subtle) !important;"
    "}"
    "[data-testid='stDeployButton'], [data-testid='stAppDeployButton'], .stDeployButton {"
    "  display: none !important;"
    "}"
    "[data-testid='stStatusWidget'] {"
    "  display: none !important;"
    "}"
    "[data-stale='true'], [data-stale='true'] *, .stApp [data-stale='true'], [data-testid='stAppViewBlockContainer'] [data-stale='true'], [data-testid='stVerticalBlock'] [data-stale='true'], [data-testid='stHorizontalBlock'] [data-stale='true'], .element-container, .stPlotlyChart, .stDataFrame, .stMarkdown {"
    "  opacity: 1 !important;"
    "  filter: none !important;"
    "  transition: none !important;"
    "}"
    "[data-testid='stSidebar'], [data-testid='stSidebarContent'] {"
    "  background-color: var(--bg-sidebar) !important;"
    "  border-right: 1px solid var(--border-subtle) !important;"
    "  color: var(--text-primary) !important;"
    "}"
    ".block-container {"
    "  padding-top: 2.0rem !important;"
    "  padding-bottom: 3rem !important;"
    "  max-width: 1440px !important;"
    "}"
    "h1, h2, h3, h4, h5, h6, p, span, label, div {"
    "  color: var(--text-primary);"
    "}"
    "[data-testid='stWidgetLabel'] p, [data-testid='stWidgetLabel'] label {"
    "  color: var(--text-secondary) !important;"
    "  font-size: 12.5px !important;"
    "  font-weight: 500 !important;"
    "}"
    "div[data-baseweb='select'] > div, div[data-baseweb='input'] > div, div[data-baseweb='base-input'], input, textarea {"
    "  background-color: var(--bg-input) !important;"
    "  color: var(--text-primary) !important;"
    "  border-color: var(--border-subtle) !important;"
    "  border-radius: 8px !important;"
    "}"
    "div[data-baseweb='popover'] > div, ul[role='listbox'], li[role='option'] {"
    "  background-color: rgb(24, 26, 33) !important;"
    "  color: var(--text-primary) !important;"
    "}"
    "li[role='option']:hover {"
    "  background-color: rgb(38, 42, 54) !important;"
    "}"
    ".stButton > button, .stDownloadButton > button, [data-testid='stPopover'] > div > button {"
    "  background-color: rgb(25, 28, 35) !important;"
    "  color: var(--text-primary) !important;"
    "  border: 1px solid var(--border-subtle) !important;"
    "  border-radius: 8px !important;"
    "  font-size: 13px !important;"
    "  font-weight: 500 !important;"
    "  padding: 0.42rem 0.75rem !important;"
    "  transition: background-color 0.15s ease, border-color 0.15s ease !important;"
    "  overflow: hidden !important;"
    "  text-overflow: ellipsis !important;"
    "  white-space: nowrap !important;"
    "}"
    ".stButton > button:hover, .stDownloadButton > button:hover, [data-testid='stPopover'] > div > button:hover {"
    "  background-color: rgb(35, 39, 49) !important;"
    "  border-color: rgb(75, 85, 99) !important;"
    "  color: rgb(255, 255, 255) !important;"
    "  white-space: normal !important;"
    "  height: auto !important;"
    "  z-index: 20 !important;"
    "}"
    ".stButton > button[kind='primary'] {"
    "  background: linear-gradient(180deg, rgb(59, 130, 246) 0%, rgb(37, 99, 235) 100%) !important;"
    "  border-color: rgb(59, 130, 246) !important;"
    "  color: rgb(255, 255, 255) !important;"
    "  font-weight: 600 !important;"
    "}"
    "div[role='radiogroup'] {"
    "  gap: 4px !important;"
    "}"
    "div[role='radiogroup'] > label {"
    "  background-color: transparent !important;"
    "  border: 1px solid transparent !important;"
    "  border-radius: 8px !important;"
    "  padding: 8px 12px !important;"
    "  margin: 0 !important;"
    "  width: 100% !important;"
    "}"
    "div[role='radiogroup'] > label:hover {"
    "  background-color: rgb(26, 28, 35) !important;"
    "}"
    "div[role='radiogroup'] > label[data-checked='true'], div[role='radiogroup'] > label:has(input:checked) {"
    "  background-color: rgb(31, 34, 43) !important;"
    "  border-color: rgb(52, 57, 70) !important;"
    "}"
    "div[role='radiogroup'] > label p {"
    "  color: var(--text-primary) !important;"
    "  font-size: 13.5px !important;"
    "  font-weight: 500 !important;"
    "}"
    ".ember-header {"
    "  background: linear-gradient(180deg, rgb(23, 25, 31) 0%, rgb(18, 20, 25) 100%);"
    "  border: 1px solid var(--border-subtle);"
    "  border-radius: 14px;"
    "  padding: 18px 22px;"
    "  margin-bottom: 16px;"
    "}"
    ".ember-brand-row {"
    "  display: flex;"
    "  align-items: center;"
    "  justify-content: space-between;"
    "  margin-bottom: 10px;"
    "}"
    ".ember-brand {"
    "  display: flex;"
    "  align-items: center;"
    "  gap: 12px;"
    "}"
    ".ember-brand-title {"
    "  font-size: 22px;"
    "  font-weight: 700;"
    "  letter-spacing: -0.3px;"
    "  color: var(--text-primary);"
    "  margin: 0;"
    "}"
    ".ember-status-list {"
    "  display: grid;"
    "  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));"
    "  gap: 6px 22px;"
    "  margin: 0;"
    "  padding: 10px 0 0 18px;"
    "  border-top: 1px solid var(--border-subtle);"
    "  color: var(--text-secondary);"
    "  font-size: 13px;"
    "  line-height: 1.55;"
    "}"
    ".ember-status-list li {"
    "  color: var(--text-secondary);"
    "}"
    ".ember-status-list strong {"
    "  color: var(--text-primary);"
    "  font-weight: 600;"
    "}"
    ".ember-card {"
    "  background: linear-gradient(180deg, rgb(24, 26, 32) 0%, rgb(19, 21, 26) 100%);"
    "  border: 1px solid var(--border-subtle);"
    "  border-radius: 14px;"
    "  padding: 18px 20px;"
    "  margin-bottom: 14px;"
    "}"
    ".ember-kpi-label {"
    "  font-size: 12.5px;"
    "  font-weight: 500;"
    "  color: var(--text-secondary);"
    "  margin-bottom: 6px;"
    "}"
    ".ember-kpi-value {"
    "  font-size: 28px;"
    "  font-weight: 700;"
    "  letter-spacing: -0.6px;"
    "  color: var(--text-primary);"
    "  font-family: 'Inter', sans-serif;"
    "  line-height: 1.15;"
    "}"
    ".ember-kpi-delta {"
    "  font-size: 12.5px;"
    "  margin-top: 8px;"
    "  font-family: 'JetBrains Mono', monospace;"
    "}"
    ".delta-pos { color: var(--accent-green); }"
    ".delta-warn { color: var(--accent-amber); }"
    ".delta-crit { color: var(--accent-rose); }"
    ".delta-muted { color: var(--text-secondary); font-family: 'Inter', sans-serif; }"
    ".ember-section-title {"
    "  font-size: 17px;"
    "  font-weight: 600;"
    "  color: var(--text-primary);"
    "  margin: 6px 0 12px 0;"
    "  letter-spacing: -0.2px;"
    "}"
    ".ember-note {"
    "  background-color: rgb(18, 20, 25);"
    "  border: 1px solid var(--border-subtle);"
    "  border-left: 3px solid var(--accent-blue);"
    "  border-radius: 8px;"
    "  padding: 10px 14px;"
    "  font-size: 12.8px;"
    "  color: var(--text-secondary);"
    "  line-height: 1.5;"
    "  margin-top: 6px;"
    "  margin-bottom: 14px;"
    "}"
    ".ember-note strong {"
    "  color: var(--text-primary);"
    "}"
    ".ember-scenario-box {"
    "  background-color: rgb(22, 24, 30);"
    "  border: 1px solid var(--border-subtle);"
    "  border-radius: 10px;"
    "  padding: 11px 13px;"
    "  font-size: 12px;"
    "  line-height: 1.48;"
    "  color: var(--text-secondary);"
    "  margin-top: 6px;"
    "  margin-bottom: 10px;"
    "}"
    ".ember-scenario-box div {"
    "  margin-bottom: 4px;"
    "  color: var(--text-secondary);"
    "}"
    ".ember-scenario-box strong {"
    "  color: var(--text-primary);"
    "}"
    "@keyframes runningSweep {"
    "  0% { background-position: 200% center; }"
    "  100% { background-position: -200% center; }"
    "}"
    ".running-shimmer {"
    "  display: inline-block;"
    "  font-size: 14px;"
    "  font-weight: 700;"
    "  letter-spacing: 0.5px;"
    "  background: linear-gradient(90deg, rgb(90, 100, 118) 0%, rgb(255, 255, 255) 50%, rgb(90, 100, 118) 100%);"
    "  background-size: 200% auto;"
    "  -webkit-background-clip: text;"
    "  -webkit-text-fill-color: transparent;"
    "  animation: runningSweep 2.0s linear infinite;"
    "}"
    ".ember-table {"
    "  width: 100%;"
    "  border-collapse: collapse;"
    "  font-size: 13px;"
    "  margin-top: 4px;"
    "}"
    ".ember-table th {"
    "  text-align: left;"
    "  padding: 10px 12px;"
    "  background-color: rgb(25, 27, 34);"
    "  color: var(--text-secondary);"
    "  font-weight: 600;"
    "  font-size: 12px;"
    "  border-bottom: 1px solid var(--border-subtle);"
    "}"
    ".ember-table td {"
    "  padding: 10px 12px;"
    "  border-bottom: 1px solid rgb(28, 31, 38);"
    "  color: var(--text-primary);"
    "}"
    ".ember-table tr:hover td {"
    "  background-color: rgb(24, 27, 34);"
    "}"
    ".dot-green { display:inline-block; width:8px; height:8px; border-radius:50%; background:rgb(16, 185, 129); margin-right:6px; }"
    ".dot-amber { display:inline-block; width:8px; height:8px; border-radius:50%; background:rgb(245, 158, 11); margin-right:6px; }"
    ".dot-rose { display:inline-block; width:8px; height:8px; border-radius:50%; background:rgb(244, 63, 94); margin-right:6px; }"
    "</style>"
)


BRAND_SVG = (
    "<svg width='28' height='28' viewBox='0 0 32 32' fill='none' xmlns='http://www.w3.org/2000/svg'>"
    "<circle cx='16' cy='16' r='14' fill='rgb(244, 245, 247)'/>"
    "<path d='M10 21C10 14.5 15.5 10 22 10C22 16.5 17.5 22 10 21Z' fill='rgb(13, 14, 17)'/>"
    "<path d='M13 19L20 12' stroke='rgb(244, 245, 247)' stroke-width='2' stroke-linecap='round'/>"
    "</svg>"
)


def tr(en_text: str, vi_text: str) -> str:
    return vi_text if st.session_state.get("lang", "en") == "vi" else en_text


def init_session_state() -> None:
    if "initialized" in st.session_state:
        return
    st.session_state.initialized = True
    st.session_state.lang = "en"
    st.session_state.auto_run = False

    default_map_path = ROOT_DIR / "config" / "maps" / "default_farm_map.csv"
    specs = load_map_from_csv(default_map_path) if default_map_path.exists() else generate_default_zones()
    scen = load_scenario("normal", ROOT_DIR / "config" / "scenarios")

    farm = Farm(scenario=scen, zone_specs=specs, seed=42)
    suite = AdaptiveSensorSuite(list(farm.zones.keys()), seed=42)
    mqtt = MQTTClient()
    mqtt.connect()
    repo = Repository(db_path=ROOT_DIR / "data" / "virtual_farm.db")

    st.session_state.farm = farm
    st.session_state.sensor_suite = suite
    st.session_state.mqtt = mqtt
    st.session_state.repo = repo
    st.session_state.history = []
    st.session_state.sensor_log = []

    for _ in range(18):
        advance_simulation_tick(dt_minutes=10)


def advance_simulation_tick(dt_minutes: int = 10) -> None:
    farm: Farm = st.session_state.farm
    suite: AdaptiveSensorSuite = st.session_state.sensor_suite
    mqtt: MQTTClient = st.session_state.mqtt
    repo: Repository = st.session_state.repo

    snap = farm.step(dt_minutes=dt_minutes)
    agg = farm.aggregate_metrics()
    st.session_state.history.append(agg)
    if len(st.session_state.history) > 288:
        st.session_state.history = st.session_state.history[-288:]

    repo.add(agg)
    telemetry = suite.sample_farm(snap, force=False)
    if telemetry is not None:
        mqtt.publish("telemetry", telemetry)
        st.session_state.sensor_log.append(telemetry)
        if len(st.session_state.sensor_log) > 120:
            st.session_state.sensor_log = st.session_state.sensor_log[-120:]


def reload_farm_with_specs(specs: List[ZoneSpec]) -> None:
    old_farm: Farm = st.session_state.farm
    new_farm = Farm(scenario=old_farm.scenario, zone_specs=specs, seed=42)
    new_farm.sampling_policy = old_farm.sampling_policy
    st.session_state.farm = new_farm
    st.session_state.sensor_suite = AdaptiveSensorSuite(list(new_farm.zones.keys()), seed=42)
    st.session_state.history = []
    st.session_state.sensor_log = []
    for _ in range(12):
        advance_simulation_tick(dt_minutes=10)


def compute_delta_str(key: str, unit: str = "", decimals: int = 1) -> tuple[str, str]:
    hist = st.session_state.history
    if len(hist) < 2:
        return f"0.0{unit}", "delta-muted"
    curr = float(hist[-1].get(key, 0.0))
    prev_idx = max(0, len(hist) - 7)
    prev = float(hist[prev_idx].get(key, curr))
    diff = curr - prev
    arrow = "↑" if diff >= 0 else "↓"
    sign = "+" if diff >= 0 else ""
    cls = "delta-pos" if abs(diff) < 5.0 else "delta-warn"
    return f"{sign}{diff:.{decimals}f}{unit} {arrow}", cls


def render_kpi_card(label: str, value_str: str, delta_str: str, delta_cls: str, compare_text: str) -> str:
    return (
        f"<div class='ember-card'>"
        f"<div class='ember-kpi-label'>{label}</div>"
        f"<div class='ember-kpi-value'>{value_str}</div>"
        f"<div class='ember-kpi-delta'><span class='{delta_cls}'>{delta_str}</span> "
        f"<span class='delta-muted'>{compare_text}</span></div>"
        f"</div>"
    )


def build_user_friendly_recommendations(zones_flat: List[dict], agg: dict) -> List[Dict[str, str]]:
    recs: List[Dict[str, str]] = []
    if agg.get("reservoir_liters", 50000.0) < 8000.0:
        recs.append({
            "severity": "CRITICAL",
            "zone_id": tr("Water Tank", "Bể chứa"),
            "title": tr("Low Water Tank Reserve", "Mực nước bể chứa thấp"),
            "detail": tr("Main irrigation reservoir is running low.", "Lượng nước dự trữ trong bể chính đang xuống thấp."),
            "recommendation": tr("Refill the water tank or open rainwater harvesting.", "Bơm bổ sung nước vào bể hoặc thu gom nước mưa."),
        })

    for z in zones_flat:
        zid = z["zone_id"]
        m = z["soil_moisture_pct"]
        temp = z["local_air_temp_c"]
        ph = z["soil_ph"]
        dis = z["disease_risk_pct"]
        nit = z["nitrogen_mg_kg"]

        if m < 20.0:
            recs.append({
                "severity": "CRITICAL",
                "zone_id": zid,
                "title": f"{tr('Dry Soil', 'Đất khô hạn')} — {m:.1f}%",
                "detail": tr("Root zone moisture has dropped below the safe threshold.", "Độ ẩm vùng rễ đã tụt xuống dưới mức an toàn cho cây."),
                "recommendation": tr("Apply 400 L of Drip Irrigation and enable Surface Mulch.", "Tưới nhỏ giọt ngay 400 Lít nước và bật phủ rơm giữ ẩm."),
            })
        elif m > 45.0:
            recs.append({
                "severity": "WARNING",
                "zone_id": zid,
                "title": f"{tr('Excess Soil Water', 'Đất thừa ẩm')} — {m:.1f}%",
                "detail": tr("Soil is overly saturated and roots may lack oxygen.", "Đất đang quá ướt, rễ cây có nguy cơ thiếu oxy."),
                "recommendation": tr("Close the Rain Roof to 100% and pause watering.", "Đóng mái che mưa 100% và tạm ngưng tưới nước."),
            })

        if temp > 33.0:
            recs.append({
                "severity": "CRITICAL",
                "zone_id": zid,
                "title": f"{tr('High Heat Stress', 'Căng thẳng nhiệt độ cao')} — {temp:.1f}°C",
                "detail": tr("High air temperature is causing rapid leaf water loss.", "Nhiệt độ không khí cao làm lá cây mất nước rất nhanh."),
                "recommendation": tr("Pull Shade Net to 65% and turn on Cooling Mist.", "Kéo lưới che nắng lên 65% và bật phun sương hạ nhiệt."),
            })

        if nit < 85.0:
            recs.append({
                "severity": "WARNING",
                "zone_id": zid,
                "title": f"{tr('Low Soil Nitrogen', 'Thiếu hụt Đạm trong đất')} — {nit:.0f} mg/kg",
                "detail": tr("Nitrogen has been depleted by crop uptake or rain leaching.", "Lượng đạm đã giảm do cây hút hoặc bị nước mưa rửa trôi."),
                "recommendation": tr("Apply Balanced 20-20-20 Fertilizer in Farm Controls.", "Bón bổ sung phân cân bằng 20-20-20 tại mục Điều khiển."),
            })

        if ph < 5.5 or ph > 7.3:
            recs.append({
                "severity": "WARNING",
                "zone_id": zid,
                "title": f"{tr('Unbalanced Soil pH', 'Độ pH đất mất cân bằng')} — pH {ph:.2f}",
                "detail": tr("Roots cannot absorb nutrients efficiently outside pH 6.0-6.8.", "Rễ cây khó hấp thụ phân bón khi pH nằm ngoài khoảng 6.0-6.8."),
                "recommendation": tr("Add Lime to raise pH or add Sulfur to lower pH.", "Bón Vôi nếu đất chua hoặc bón Lưu huỳnh nếu đất kiềm."),
            })

        if dis > 35.0:
            recs.append({
                "severity": "WARNING",
                "zone_id": zid,
                "title": f"{tr('Leaf Fungal Risk', 'Nguy cơ nấm hại lá')} — {dis:.0f}%",
                "detail": tr("High humidity and wet leaves favor fungal spores.", "Độ ẩm cao và lá ướt kéo dài tạo điều kiện cho nấm phát triển."),
                "recommendation": tr("Increase Ventilation Fan speed and spray Bio-Fungicide.", "Tăng tốc độ quạt thông gió và phun chế phẩm trừ nấm."),
            })

    if not recs:
        recs.append({
            "severity": "OK",
            "zone_id": tr("All Plots", "Toàn nông trại"),
            "title": tr("All Plots Operating in Optimal Range", "Tất cả phân khu đang ở trạng thái tối ưu"),
            "detail": tr("Soil moisture, temperature, pH, and plant health are balanced across the farm.", "Độ ẩm đất, nhiệt độ, pH và sức khỏe cây trồng đều nằm trong ngưỡng lý tưởng."),
            "recommendation": tr("Continue current schedule and monitor trend charts.", "Duy trì lịch chăm sóc hiện tại và theo dõi biểu đồ xu hướng."),
        })
    return recs


def render_microsoft_style_guide(active_page: str) -> None:
    st.markdown(f"<h4 style='margin-top:0;'>{tr('Interactive Workspace Guide', 'Hướng dẫn đọc & thao tác màn hình này')}</h4>", unsafe_allow_html=True)
    if active_page == "overview":
        guide_en = (
            "1. **Top Summary Cards**: Display the four most important farm readings right now:\n"
            "   - **Average Soil Moisture**: Ideal range is **24% to 34%**. Below 20% means roots are drying out; above 42% means excess water.\n"
            "   - **Air Temperature**: Ideal range is **18°C to 28°C**. High heat accelerates water loss.\n"
            "   - **Crop Health Score**: Combined score from **0 to 100%**. Above 85% indicates healthy growth.\n"
            "   - **Soil Nitrogen Level**: Ideal range is **95 to 150 mg/kg**.\n"
            "2. **Spatial Farm Map**: Shows your farm layout by row and column. Select any layer in the dropdown to compare plots visually.\n"
            "3. **Concise Zone Summary**: A clean 6-column table summarizing every plot without horizontal scrolling."
        )
        guide_vi = (
            "1. **4 Thẻ Chỉ Số Đầu Trang**: Hiển thị 4 thông số quan trọng nhất của nông trại:\n"
            "   - **Độ ẩm đất trung bình**: Mức tốt nhất từ **24% đến 34%**. Dưới 20% là đất bị khô; trên 42% là thừa nước.\n"
            "   - **Nhiệt độ không khí**: Mức tốt nhất **18°C đến 28°C**. Nhiệt độ quá cao làm cây mất nước nhanh.\n"
            "   - **Điểm sức khỏe cây trồng**: Thang điểm từ **0 đến 100%**. Trên 85% là cây phát triển tốt.\n"
            "   - **Hàm lượng Đạm trong đất**: Mức tốt nhất từ **95 đến 150 mg/kg**.\n"
            "2. **Bản đồ Không gian Nông trại**: Hiển thị vị trí từng ô đất theo hàng và cột. Chọn lớp thông số để so sánh màu sắc giữa các ô.\n"
            "3. **Bảng Tóm tắt Phân khu**: Cô đọng đúng 6 cột cốt lõi giúp bạn đọc nhanh toàn bộ nông trại mà không bị tràn ngang."
        )
        st.markdown(tr(guide_en, guide_vi))
    elif active_page == "controls":
        guide_en = (
            "1. **Target Plot Selector**: Choose whether your command applies to **All Plots** or a single plot.\n"
            "2. **Watering & Irrigation Method**:\n"
            "   - **Drip Irrigation**: Sends 92% of water directly to roots while keeping leaves dry.\n"
            "   - **Overhead Sprinkler / Mist**: Cools the canopy during hot afternoons.\n"
            "3. **Covers & Microclimate Controls**: Use the **Shade Net** to block harsh sunlight, close the **Rain Roof** during heavy downpours, or run **Ventilation Fans** to dry wet leaves.\n"
            "4. **Soil Nutrients & pH Balance**: Apply **Fertilizer Formulas** to replenish Nitrogen, Phosphorus, and Potassium, or use **Lime** and **Sulfur** to keep soil pH between 6.0 and 6.8."
        )
        guide_vi = (
            "1. **Chọn Phân Khu Áp Dụng**: Chọn tác động lên **Toàn bộ các phân khu** hoặc từng ô đất riêng lẻ.\n"
            "2. **Tưới Nước & Phương Pháp Tưới**:\n"
            "   - **Tưới nhỏ giọt**: Đưa 92% nước thẳng vào vùng rễ, giữ khô lá để ngừa bệnh nấm.\n"
            "   - **Tưới phun mưa / Phun sương**: Làm mát tán lá nhanh vào buổi trưa nắng gắt.\n"
            "3. **Che Chắn & Điều Hòa Vi Khí Hậu**: Kéo **Lưới che nắng** khi nắng gắt, đóng **Mái che mưa** khi mưa bão lớn để tránh trôi phân bón, hoặc bật **Quạt thông gió** làm khô lá.\n"
            "4. **Bón Phân & Cân Bằng Độ pH**: Bổ sung **Công thức phân bón** khi thiếu hụt dinh dưỡng, hoặc bón **Vôi / Lưu huỳnh** để giữ độ pH đất trong khoảng 6.0 đến 6.8."
        )
        st.markdown(tr(guide_en, guide_vi))
    elif active_page == "charts":
        guide_en = (
            "1. **Separate Focused Cards**: Each chart is placed in its own spacious card so labels and curves never collide.\n"
            "2. **Automatic Interpretation Notes**: Read the blue note box underneath each chart to understand what an upward or downward trend means for your crops.\n"
            "3. **Cause & Effect**:\n"
            "   - Rising afternoon **Air Temperature** accelerates water evaporation, causing **Soil Moisture** to decline faster.\n"
            "   - Heavy rain increases **Soil Moisture** but washes **Soil Nitrogen** downward."
        )
        guide_vi = (
            "1. **Biểu Đồ Tách Biệt Rõ Ràng**: Mỗi đồ thị nằm trong một khung độc lập giúp đường biểu diễn và chữ không bao giờ đè lên nhau.\n"
            "2. **Ghi Chú Giải Thích Tự Động**: Đọc hộp ghi chú phía dưới mỗi biểu đồ để hiểu ngay khi đường đồ thị tăng hay giảm thì có ý nghĩa gì đối với cây trồng.\n"
            "3. **Quy Luật Nhân Quả**:\n"
            "   - Khi **Nhiệt độ không khí** tăng cao vào buổi trưa, tốc độ bốc hơi nước tăng làm **Độ ẩm đất** giảm nhanh hơn.\n"
            "   - Khi mưa lớn kéo dài, **Độ ẩm đất** tăng lên nhưng **Đạm trong đất** bị giảm do rửa trôi."
        )
        st.markdown(tr(guide_en, guide_vi))
    elif active_page == "sensors":
        guide_en = (
            "1. **Day & Night Sampling Schedule**: Plants transpire actively from **06:00 to 18:00**, so sensors record every **10 minutes**. During evening from **18:00 to 22:00** and night from **22:00 to 06:00**, conditions change slowly, so intervals expand to **30 and 60 minutes**.\n"
            "2. **Cost & Battery Summary**: Shows how much sensor battery and monthly operating expense you save by avoiding unnecessary nighttime readings.\n"
            "3. **Sensor Reliability Testing**: Simulate a disconnected, stuck, or noisy sensor to see how the monitoring system responds."
        )
        guide_vi = (
            "1. **Lịch Đo Cảm Biến Ngày & Đêm**: Ban ngày từ **06:00 đến 18:00** cây quang hợp và thoát hơi nước mạnh nên cảm biến đo **mỗi 10 phút**. Buổi tối từ **18:00 đến 22:00** và ban đêm từ **22:00 đến 06:00** môi trường ổn định nên giãn chu kỳ ra **30 và 60 phút**.\n"
            "2. **Tóm Tắt Tiết Kiệm Pin & Chi Phí**: Cho biết tỷ lệ tiết kiệm pin và chi phí vận hành hàng tháng nhờ giảm số lần đo dư thừa vào ban đêm.\n"
            "3. **Giả Lập Độ Tin Cậy Cảm Biến**: Thử nghiệm tình huống cảm biến bị mất kết nối, kẹt số đo hoặc nhiễu tín hiệu."
        )
        st.markdown(tr(guide_en, guide_vi))
    else:
        guide_en = (
            "1. **Built-in Farm Layouts**: Load a ready-made 6-plot farm, a sloped hillside farm, or a hydroponic greenhouse.\n"
            "2. **Custom Grid Generator**: Pick any number of rows and columns to create a new farm layout automatically.\n"
            "3. **Interactive Table & CSV**: Edit plot names, crops, soil types, elevation, and moisture directly in the table, apply them to the live simulation, or download the `.csv` file."
        )
        guide_vi = (
            "1. **Bản Đồ Mẫu Tích Hợp Sẵn**: Nạp nhanh nông trại 6 ô tiêu chuẩn, nông trại đồi dốc bậc thang hoặc nhà kính thủy canh.\n"
            "2. **Tạo Bản Đồ Lưới Tùy Chỉnh**: Chọn số hàng ngang và số cột dọc bất kỳ để tạo sơ đồ nông trại mới.\n"
            "3. **Chỉnh Sửa Bảng & Tải File CSV**: Sửa trực tiếp tên phân khu, loại cây, loại đất, độ cao địa hình trên bảng rồi áp dụng vào mô phỏng hoặc tải file `.csv` về máy."
        )
        st.markdown(tr(guide_en, guide_vi))


def render_top_header_and_guide(active_page: str) -> None:
    farm: Farm = st.session_state.farm
    agg = farm.aggregate_metrics()
    lang = st.session_state.get("lang", "en")
    scen_meta = SCENARIO_CATALOG.get(farm.scenario.id, SCENARIO_CATALOG["normal"])[lang]

    top_col1, top_col2, top_col3 = st.columns([6.2, 2.2, 1.6])
    with top_col1:
        day_phase = tr("Daytime Active Phase", "Khung giờ Ban ngày") if agg["is_daytime"] else tr("Nighttime Dormant Phase", "Khung giờ Ban đêm")
        auto_sample_min = agg["sampling_interval_min"]
        auto_ctrl_zones = sum(1 for z in farm.zones.values() if z.actuators.auto_control_enabled)
        running_badge = f"<span class='running-shimmer'>{tr('Running', 'Đang chạy')}</span>" if st.session_state.get("auto_run", False) else ""
        header_html = (
            f"<div class='ember-header'>"
            f"<div class='ember-brand-row'>"
            f"<div class='ember-brand'>{BRAND_SVG}<h1 class='ember-brand-title'>Virtual Farm Lab</h1></div>"
            f"<div>{running_badge}</div>"
            f"</div>"
            f"<ul class='ember-status-list'>"
            f"<li><strong>{tr('Simulation Clock', 'Thời gian mô phỏng')}:</strong> {agg['timestamp']} — {day_phase}</li>"
            f"<li><strong>{tr('Weather Environment', 'Môi trường thời tiết')}:</strong> {scen_meta['title']} — {agg['air_temp_c']}°C, {agg['humidity_pct']}% RH</li>"
            f"<li><strong>{tr('Sensor Sampling Interval', 'Chu kỳ lấy mẫu cảm biến')}:</strong> {tr('Every', 'Mỗi')} {auto_sample_min} {tr('minutes', 'phút')} — {agg['samples_taken']} {tr('readings collected', 'lần đo đã ghi nhận')}</li>"
            f"<li><strong>{tr('Automation Status', 'Trạng thái tự động')}:</strong> {auto_ctrl_zones}/{len(farm.zones)} {tr('plots running automatic climate and water control', 'phân khu đang bật điều khiển tự động')}</li>"
            f"</ul>"
            f"</div>"
        )
        st.markdown(header_html, unsafe_allow_html=True)

    with top_col2:
        with st.popover(tr("Interactive User Guide", "Hướng dẫn sử dụng"), width="stretch"):
            render_microsoft_style_guide(active_page)

    with top_col3:
        lang_label = "Tiếng Việt" if lang == "en" else "English"
        if st.button(f"{tr('Language', 'Ngôn ngữ')}: {lang_label}", key="btn_lang_toggle", type="primary", width="stretch", help=tr("Switch interface language between English and Vietnamese.", "Chuyển đổi ngôn ngữ hiển thị giữa Tiếng Anh và Tiếng Việt.")):
            st.session_state.lang = "vi" if lang == "en" else "en"
            st.rerun()


def render_overview_page() -> None:
    farm: Farm = st.session_state.farm
    agg = farm.aggregate_metrics()
    vs_text = tr("vs 1 hour ago", "so với 1 giờ trước")

    m_delta, m_cls = compute_delta_str("avg_soil_moisture_pct", "%", 1)
    t_delta, t_cls = compute_delta_str("air_temp_c", "°C", 1)
    h_delta, h_cls = compute_delta_str("avg_crop_health_pct", "%", 1)
    n_delta, n_cls = compute_delta_str("avg_nitrogen_mg_kg", " mg/kg", 1)

    c1, c2, c3, c4 = st.columns(4)
    with c1:
        st.markdown(
            render_kpi_card(
                tr("Average Soil Moisture", "Độ ẩm đất trung bình"),
                f"{agg['avg_soil_moisture_pct']:.1f}%",
                m_delta,
                m_cls,
                vs_text,
            ),
            unsafe_allow_html=True,
        )
    with c2:
        st.markdown(
            render_kpi_card(
                tr("Air Temperature", "Nhiệt độ không khí"),
                f"{agg['air_temp_c']:.1f}°C",
                t_delta,
                t_cls,
                vs_text,
            ),
            unsafe_allow_html=True,
        )
    with c3:
        st.markdown(
            render_kpi_card(
                tr("Crop Health Score", "Điểm sức khỏe cây trồng"),
                f"{agg['avg_crop_health_pct']:.1f}%",
                h_delta,
                h_cls,
                vs_text,
            ),
            unsafe_allow_html=True,
        )
    with c4:
        st.markdown(
            render_kpi_card(
                tr("Soil Nitrogen Level", "Hàm lượng Đạm trong đất"),
                f"{agg['avg_nitrogen_mg_kg']:.1f} mg/kg",
                n_delta,
                n_cls,
                vs_text,
            ),
            unsafe_allow_html=True,
        )

    left_col, right_col = st.columns([1.35, 1.0])
    zones_flat = [z.flat_summary() for z in farm.zones.values()]

    with left_col:
        st.markdown(f"<div class='ember-section-title'>{tr('Spatial Farm Map', 'Bản đồ Không gian Nông trại')}</div>", unsafe_allow_html=True)
        metric_options = {
            "soil_moisture_pct": tr("Soil Moisture", "Độ ẩm đất"),
            "health_score_pct": tr("Crop Health", "Sức khỏe cây trồng"),
            "local_air_temp_c": tr("Plot Air Temperature", "Nhiệt độ phân khu"),
            "nitrogen_mg_kg": tr("Soil Nitrogen", "Đạm trong đất"),
            "soil_ph": tr("Soil pH", "Độ pH đất"),
            "elevation_m": tr("Terrain Elevation", "Cao độ địa hình"),
        }
        selected_metric = st.selectbox(
            tr("Select map layer to visualize", "Chọn lớp thông số hiển thị trên bản đồ"),
            options=list(metric_options.keys()),
            format_func=lambda k: metric_options[k],
            help=tr("Choose which physical measurement to color-code across the 2D farm plots.", "Chọn chỉ số vật lý để tô màu trực quan trên lưới các ô đất."),
        )

        max_r = max(z["row"] for z in zones_flat) + 1
        max_c = max(z["col"] for z in zones_flat) + 1
        z_mat = np.full((max_r, max_c), np.nan)
        text_mat = [["" for _ in range(max_c)] for _ in range(max_r)]

        unit_map = {
            "soil_moisture_pct": "%",
            "health_score_pct": "%",
            "local_air_temp_c": "°C",
            "nitrogen_mg_kg": " mg/kg",
            "soil_ph": " pH",
            "elevation_m": " m",
        }
        u_str = unit_map.get(selected_metric, "")

        for zf in zones_flat:
            r, c = zf["row"], zf["col"]
            val = float(zf[selected_metric])
            z_mat[r, c] = val
            text_mat[r][c] = f"<b>{zf['zone_id']}</b><br>{zf['crop_type']}<br>{val:.1f}{u_str}"

        colorscale = "Tealgrn" if selected_metric in ("soil_moisture_pct", "health_score_pct", "nitrogen_mg_kg") else "YlOrRd"
        fig_map = go.Figure(
            data=go.Heatmap(
                z=z_mat,
                text=text_mat,
                texttemplate="%{text}",
                textfont={"size": 12, "color": "rgb(244, 245, 247)"},
                colorscale=colorscale,
                showscale=True,
                xgap=6,
                ygap=6,
                hoverinfo="text",
            )
        )
        fig_map.update_layout(
            height=320,
            margin=dict(l=20, r=20, t=16, b=20),
            paper_bgcolor="rgb(21, 23, 28)",
            plot_bgcolor="rgb(21, 23, 28)",
            font=dict(color="rgb(244, 245, 247)", family="Inter, sans-serif", size=12),
            xaxis=dict(
                tickvals=list(range(max_c)),
                ticktext=[f"{tr('Column', 'Cột')} {c + 1}" for c in range(max_c)],
                automargin=True,
                showgrid=False,
            ),
            yaxis=dict(
                tickvals=list(range(max_r)),
                ticktext=[f"{tr('Row', 'Hàng')} {r + 1}" for r in range(max_r)],
                autorange="reversed",
                automargin=True,
                showgrid=False,
            ),
        )
        st.plotly_chart(fig_map, key="plotly_farm_map", width="stretch", config={"displayModeBar": False})

        st.markdown(
            f"<div class='ember-note'><strong>{tr('How to read this map', 'Cách đọc bản đồ')}:</strong> "
            f"{tr('Each block represents one physical plot on your farm. Higher elevation plots naturally drain excess surface rainwater into lower neighboring plots.', 'Mỗi ô đại diện cho một phân khu canh tác thực tế. Các ô có cao độ lớn hơn sẽ tự động dồn nước chảy tràn bề mặt xuống các ô thấp hơn bên cạnh khi mưa lớn.')}</div>",
            unsafe_allow_html=True,
        )

    with right_col:
        st.markdown(f"<div class='ember-section-title'>{tr('Active Farm Recommendations', 'Khuyến nghị Vận hành Nông trại')}</div>", unsafe_allow_html=True)
        alerts = build_user_friendly_recommendations(zones_flat, agg)
        for al in alerts[:5]:
            sev = al["severity"]
            dot_cls = "dot-rose" if sev == "CRITICAL" else ("dot-amber" if sev == "WARNING" else "dot-green")
            card_html = (
                f"<div class='ember-card' style='padding:13px 16px; margin-bottom:10px;'>"
                f"<div style='font-size:13.5px; font-weight:600; margin-bottom:4px;'>"
                f"<span class='{dot_cls}'></span>{al['zone_id']} — {al['title']}</div>"
                f"<div style='font-size:12.5px; color:rgb(160,168,182); margin-bottom:4px;'>{al['detail']}</div>"
                f"<div style='font-size:12px; color:rgb(59,130,246); font-weight:500;'>"
                f"{tr('Recommended action', 'Hành động đề xuất')}: {al['recommendation']}</div>"
                f"</div>"
            )
            st.markdown(card_html, unsafe_allow_html=True)

    st.markdown(f"<div class='ember-section-title'>{tr('Concise Zone Summary', 'Bảng Tóm tắt Trạng thái Các Phân khu')}</div>", unsafe_allow_html=True)
    rows_html = ""
    for zf in zones_flat:
        h_val = zf["health_score_pct"]
        dot = "dot-green" if h_val >= 80 else ("dot-amber" if h_val >= 60 else "dot-rose")
        rows_html += (
            f"<tr>"
            f"<td><strong>{zf['zone_id']}</strong> — {zf['zone_name']}</td>"
            f"<td>{zf['crop_type']}</td>"
            f"<td>{zf['soil_moisture_pct']:.1f}%</td>"
            f"<td>{zf['local_air_temp_c']:.1f}°C</td>"
            f"<td>{zf['nitrogen_mg_kg']:.0f} mg/kg · pH {zf['soil_ph']:.2f}</td>"
            f"<td><span class='{dot}'></span>{h_val:.1f}%</td>"
            f"</tr>"
        )
    table_html = (
        f"<div class='ember-card' style='padding:8px 14px; overflow-x:auto;'>"
        f"<table class='ember-table'>"
        f"<thead><tr>"
        f"<th>{tr('Zone', 'Phân khu')}</th>"
        f"<th>{tr('Crop', 'Cây trồng')}</th>"
        f"<th>{tr('Soil Moisture', 'Độ ẩm đất')}</th>"
        f"<th>{tr('Temperature', 'Nhiệt độ')}</th>"
        f"<th>{tr('Nutrients & pH', 'Dinh dưỡng & pH')}</th>"
        f"<th>{tr('Health', 'Sức khỏe')}</th>"
        f"</tr></thead>"
        f"<tbody>{rows_html}</tbody>"
        f"</table></div>"
    )
    st.markdown(table_html, unsafe_allow_html=True)


def render_controls_page() -> None:
    farm: Farm = st.session_state.farm
    zone_ids = list(farm.zones.keys())

    st.markdown(f"<div class='ember-section-title'>{tr('Farm Action Center', 'Trung tâm Điều khiển Nông trại')}</div>", unsafe_allow_html=True)

    target_options = ["ALL"] + zone_ids
    target_labels = {
        z: (tr("All Plots", "Toàn bộ các phân khu") if z == "ALL" else f"{z} — {farm.zones[z].zone_name} · {farm.zones[z].crop.crop_type}")
        for z in target_options
    }
    target_zone = st.selectbox(
        tr("Target Plot", "Phân khu áp dụng"),
        options=target_options,
        format_func=lambda z: target_labels[z],
        help=tr("Choose whether to apply your control commands to the entire farm or to one specific plot.", "Chọn áp dụng thao tác cho toàn bộ nông trại hoặc chỉ một phân khu riêng biệt."),
    )

    ref_zone = farm.zones[zone_ids[0]] if target_zone == "ALL" else farm.zones[target_zone]

    col_a, col_b = st.columns(2)

    with col_a:
        st.markdown(f"<div class='ember-card'><div class='ember-section-title' style='margin-top:0;'>{tr('Watering & Irrigation Method', 'Tưới nước & Phương pháp tưới')}</div>", unsafe_allow_html=True)
        irrig_liters = st.slider(
            tr("Water Volume in Liters", "Lượng nước tưới tính bằng Lít"),
            min_value=50,
            max_value=3000,
            value=450,
            step=50,
            help=tr("Amount of water drawn from the main reservoir. 300 Liters on a 300 m² plot equals 1 mm of water depth.", "Lượng nước lấy từ bể chứa. 300 Lít trên diện tích 300 m² tương đương lớp nước dày 1 mm."),
        )
        method_labels = {
            "drip": tr("Drip Irrigation — 92% root efficiency, keeps leaves dry", "Tưới nhỏ giọt — Hiệu suất thấm rễ 92%, giữ khô lá"),
            "sprinkler": tr("Overhead Sprinkler — 78% efficiency, cools canopy", "Tưới phun mưa — Hiệu suất 78%, làm mát tán lá"),
            "mist": tr("Fine Misting — Cools air by 3.2°C, raises humidity", "Phun sương mịn — Hạ nhiệt 3.2°C, tăng độ ẩm không khí"),
            "flood": tr("Surface Flood — Fast saturation for high-water crops", "Tưới tràn bề mặt — Làm ẩm nhanh trên diện rộng"),
        }
        irrig_method = st.selectbox(
            tr("Delivery Method", "Phương pháp cấp nước"),
            options=list(method_labels.keys()),
            format_func=lambda m: method_labels[m],
        )
        if st.button(tr("Apply Irrigation Now", "Thực hiện tưới ngay"), type="primary", width="stretch"):
            farm.apply_action("irrigate", {"liters": float(irrig_liters), "method": irrig_method}, target_zone)
            advance_simulation_tick(dt_minutes=10)
            st.rerun()
        st.markdown("</div>", unsafe_allow_html=True)

        st.markdown(f"<div class='ember-card'><div class='ember-section-title' style='margin-top:0;'>{tr('Soil Nutrients & pH Balance', 'Bón phân & Cân bằng độ pH đất')}</div>", unsafe_allow_html=True)
        preset_labels = {
            "npk_balanced": tr("Balanced Growth 20-20-20", "Phân NPK Cân bằng 20-20-20"),
            "nitrogen_boost": tr("Leafy Nitrogen Boost 30-10-10", "Phân Thúc Chồi Lá Giàu Đạm 30-10-10"),
            "bloom_pk": tr("Flowering & Fruit Boost 10-30-25", "Phân Kích Hoa & Đậu Quả 10-30-25"),
            "organic_compost": tr("Slow-Release Organic Compost", "Phân Hữu cơ Vi sinh Bền đất"),
        }
        selected_preset = st.selectbox(
            tr("Fertilizer Formula", "Công thức phân bón"),
            options=list(preset_labels.keys()),
            format_func=lambda k: preset_labels[k],
        )
        if st.button(tr("Apply Fertilizer Formula", "Bón phân theo công thức"), width="stretch"):
            farm.apply_action("fertilize_preset", {"preset_id": selected_preset}, target_zone)
            advance_simulation_tick(dt_minutes=10)
            st.rerun()

        p_col1, p_col2, p_col3 = st.columns(3)
        with p_col1:
            if st.button(tr("Add Lime ↑ pH", "Bón Vôi ↑ pH"), width="stretch", help=tr("Raises acidic soil pH by adding agricultural limestone.", "Nâng độ pH cho đất bị chua bằng vôi nông nghiệp.")):
                farm.apply_action("amend_ph", {"lime_kg_100m2": 2.5, "sulfur_kg_100m2": 0.0}, target_zone)
                advance_simulation_tick(dt_minutes=10)
                st.rerun()
        with p_col2:
            if st.button(tr("Add Sulfur ↓ pH", "Bón Lưu huỳnh ↓ pH"), width="stretch", help=tr("Lowers alkaline soil pH toward the optimal 6.0-6.8 range.", "Hạ độ pH cho đất kiềm về ngưỡng tối ưu 6.0-6.8.")):
                farm.apply_action("amend_ph", {"lime_kg_100m2": 0.0, "sulfur_kg_100m2": 2.0}, target_zone)
                advance_simulation_tick(dt_minutes=10)
                st.rerun()
        with p_col3:
            if st.button(tr("Flush Soil Salt", "Rửa mặn đất"), width="stretch", help=tr("Washes excess dissolved salts out of the root zone.", "Xả nước đẩy lượng muối tích tụ ra khỏi vùng rễ.")):
                farm.apply_action("flush_salinity", {"liters": 900.0}, target_zone)
                advance_simulation_tick(dt_minutes=10)
                st.rerun()
        st.markdown("</div>", unsafe_allow_html=True)

    with col_b:
        st.markdown(f"<div class='ember-card'><div class='ember-section-title' style='margin-top:0;'>{tr('Covers & Microclimate Controls', 'Che chắn & Điều hòa Vi khí hậu')}</div>", unsafe_allow_html=True)
        shade_val = st.slider(
            tr("Sun Shade Net Coverage %", "Mức kéo lưới che nắng %"),
            min_value=0,
            max_value=90,
            value=int(ref_zone.actuators.shade_pct),
            step=5,
            help=tr("Reduces intense sunlight, cools leaf temperature, and slows water loss.", "Giảm bức xạ nắng gắt, hạ nhiệt độ tán lá và giảm bốc hơi nước."),
        )
        rain_val = st.slider(
            tr("Retractable Rain Roof %", "Mức đóng mái che mưa %"),
            min_value=0,
            max_value=100,
            value=int(ref_zone.actuators.rain_cover_pct),
            step=10,
            help=tr("Blocks heavy rain from flooding soil and washing away nutrients.", "Ngăn mưa lớn gây ngập úng vùng rễ và rửa trôi phân bón."),
        )
        fan_val = st.slider(
            tr("Ventilation Fan Speed %", "Tốc độ quạt thông gió %"),
            min_value=0,
            max_value=100,
            value=int(ref_zone.actuators.ventilation_fan_pct),
            step=10,
            help=tr("Circulates air to cool the plot and dry wet leaves to stop fungal growth.", "Tăng lưu thông gió giúp hạ nhiệt và làm khô lá để ngừa bệnh nấm."),
        )
        light_val = st.slider(
            tr("Supplemental Grow Light", "Cường độ đèn quang hợp bổ sung"),
            min_value=0,
            max_value=500,
            value=int(ref_zone.actuators.grow_light_umol),
            step=50,
            help=tr("Provides artificial photosynthetic light during cloudy days or evening hours.", "Bổ sung ánh sáng nhân tạo giúp cây quang hợp khi trời âm u."),
        )

        t_col1, t_col2 = st.columns(2)
        with t_col1:
            mulch_on = st.toggle(tr("Surface Mulch Cover", "Phủ rơm giữ ẩm gốc"), value=ref_zone.actuators.mulch_active)
            mist_on = st.toggle(tr("Cooling Mist Nozzles", "Béc phun sương làm mát"), value=ref_zone.actuators.misting_Active)
            auto_on = st.toggle(tr("Automatic Smart Control", "Chế độ tự động thông minh"), value=ref_zone.actuators.auto_control_enabled)
        with t_col2:
            wind_on = st.toggle(tr("Perimeter Windbreak Net", "Lưới chắn gió quanh vườn"), value=ref_zone.actuators.windbreak_active)
            heat_on = st.toggle(tr("Frost Protection Heater", "Máy sưởi chống rét"), value=ref_zone.actuators.heater_active)
            co2_on = st.toggle(tr("CO2 Growth Enrichment", "Bổ sung khí CO2"), value=ref_zone.actuators.co2_enrichment_active)

        b_col1, b_col2 = st.columns(2)
        with b_col1:
            if st.button(tr("Save Climate Settings", "Áp dụng cài đặt vi khí hậu"), type="primary", width="stretch"):
                farm.apply_action("set_auto_control", {"enabled": auto_on}, target_zone)
                farm.apply_action("set_shade", {"shade_pct": float(shade_val)}, target_zone)
                farm.apply_action("set_rain_cover", {"rain_cover_pct": float(rain_val)}, target_zone)
                farm.apply_action("set_ventilation", {"fan_pct": float(fan_val)}, target_zone)
                farm.apply_action("set_grow_light", {"umol": float(light_val)}, target_zone)
                farm.apply_action("set_mulch", {"enabled": mulch_on}, target_zone)
                farm.apply_action("set_windbreak", {"enabled": wind_on}, target_zone)
                farm.apply_action("set_misting", {"enabled": mist_on}, target_zone)
                farm.apply_action("set_heater", {"enabled": heat_on, "boost_c": 4.0 if heat_on else 0.0}, target_zone)
                farm.apply_action("set_co2", {"enabled": co2_on}, target_zone)
                advance_simulation_tick(dt_minutes=10)
                st.rerun()
        with b_col2:
            if st.button(tr("Spray Bio-Fungicide", "Phun chế phẩm trừ nấm"), width="stretch", help=tr("Reduces leaf fungal disease risk by 65%.", "Giảm ngay 65% nguy cơ bệnh nấm hại lá.")):
                farm.apply_action("apply_fungicide", {}, target_zone)
                advance_simulation_tick(dt_minutes=10)
                st.rerun()
        st.markdown("</div>", unsafe_allow_html=True)


def render_charts_page() -> None:
    hist = st.session_state.history
    df = pd.DataFrame(hist)
    x_time = df["timestamp"].str.slice(11, 16) if "timestamp" in df.columns else list(range(len(df)))

    st.markdown(f"<div class='ember-section-title'>{tr('Agronomic Trends & Interpretation', 'Biểu đồ Diễn biến & Giải thích Ý nghĩa')}</div>", unsafe_allow_html=True)

    c1, c2 = st.columns(2)

    with c1:
        m_delta, m_cls = compute_delta_str("avg_soil_moisture_pct", "%", 1)
        curr_m = float(df["avg_soil_moisture_pct"].iloc[-1])
        st.markdown(
            f"<div class='ember-card' style='margin-bottom:6px;'>"
            f"<div class='ember-kpi-label'>{tr('Root-Zone Soil Moisture & Water Demand', 'Độ ẩm đất vùng rễ & Nhu cầu thoát hơi nước')}</div>"
            f"<div class='ember-kpi-value'>{curr_m:.1f}%</div>"
            f"<div class='ember-kpi-delta'><span class='{m_cls}'>{m_delta}</span> <span class='delta-muted'>{tr('vs 1 hour ago', 'so với 1 giờ trước')}</span></div>"
            f"</div>",
            unsafe_allow_html=True,
        )
        fig1 = go.Figure()
        fig1.add_trace(
            go.Scatter(
                x=x_time,
                y=df["avg_soil_moisture_pct"],
                name=tr("Soil Moisture %", "Độ ẩm đất %"),
                mode="lines",
                line=dict(color="rgb(16, 185, 129)", width=2.6, shape="spline"),
                fill="tozeroy",
                fillcolor="rgba(16, 185, 129, 0.08)",
            )
        )
        fig1.add_hline(y=24.0, line_dash="dot", line_color="rgb(245, 158, 11)")
        fig1.update_layout(
            height=260,
            margin=dict(l=46, r=24, t=38, b=40),
            paper_bgcolor="rgb(21, 23, 28)",
            plot_bgcolor="rgb(21, 23, 28)",
            font=dict(color="rgb(160, 168, 182)", size=11),
            xaxis=dict(showgrid=False, automargin=True, nticks=6),
            yaxis=dict(gridcolor="rgb(33, 36, 44)", automargin=True, title="%"),
            legend=dict(orientation="h", y=1.14, x=0),
        )
        st.plotly_chart(fig1, key="plotly_chart_moisture", width="stretch", config={"displayModeBar": False})
        m_meaning = tr(
            "What this means: Rising moisture indicates recent irrigation or rainfall soaking into the root zone. If the curve drops below 22%, plant roots struggle to absorb water and growth slows down.",
            "Ý nghĩa thông số: Đường biểu đồ đi lên cho thấy nước tưới hoặc nước mưa đang thấm vào vùng rễ. Nếu đường này tụt xuống dưới 22%, rễ cây bắt đầu thiếu nước và giảm tốc độ sinh trưởng.",
        )
        st.markdown(f"<div class='ember-note'>{m_meaning}</div>", unsafe_allow_html=True)

    with c2:
        t_delta, t_cls = compute_delta_str("air_temp_c", "°C", 1)
        curr_t = float(df["air_temp_c"].iloc[-1])
        st.markdown(
            f"<div class='ember-card' style='margin-bottom:6px;'>"
            f"<div class='ember-kpi-label'>{tr('Air Temperature & Soil Thermal Lag', 'Nhiệt độ không khí & Độ trễ nhiệt của đất')}</div>"
            f"<div class='ember-kpi-value'>{curr_t:.1f}°C</div>"
            f"<div class='ember-kpi-delta'><span class='{t_cls}'>{t_delta}</span> <span class='delta-muted'>{tr('vs 1 hour ago', 'so với 1 giờ trước')}</span></div>"
            f"</div>",
            unsafe_allow_html=True,
        )
        fig2 = go.Figure()
        fig2.add_trace(
            go.Scatter(
                x=x_time,
                y=df["air_temp_c"],
                name=tr("Air Temp °C", "Nhiệt độ khí °C"),
                mode="lines",
                line=dict(color="rgb(244, 63, 94)", width=2.4, shape="spline"),
            )
        )
        fig2.add_trace(
            go.Scatter(
                x=x_time,
                y=df["avg_soil_temp_c"],
                name=tr("Soil Temp °C", "Nhiệt độ đất °C"),
                mode="lines",
                line=dict(color="rgb(245, 158, 11)", width=2.2, dash="dash", shape="spline"),
            )
        )
        fig2.update_layout(
            height=260,
            margin=dict(l=46, r=24, t=38, b=40),
            paper_bgcolor="rgb(21, 23, 28)",
            plot_bgcolor="rgb(21, 23, 28)",
            font=dict(color="rgb(160, 168, 182)", size=11),
            xaxis=dict(showgrid=False, automargin=True, nticks=6),
            yaxis=dict(gridcolor="rgb(33, 36, 44)", automargin=True, title="°C"),
            legend=dict(orientation="h", y=1.14, x=0),
        )
        st.plotly_chart(fig2, key="plotly_chart_temp", width="stretch", config={"displayModeBar": False})
        t_meaning = tr(
            "What this means: Air temperature peaks in early afternoon, while soil warms and cools more slowly. If air temperature exceeds 32°C, deploy the shade net or cooling mist.",
            "Ý nghĩa thông số: Nhiệt độ không khí đạt đỉnh vào đầu giờ chiều, trong khi nhiệt độ đất biến đổi chậm hơn nhờ độ ẩm giữ nhiệt. Khi nhiệt độ vượt 32°C, nên kéo lưới che nắng hoặc bật phun sương.",
        )
        st.markdown(f"<div class='ember-note'>{t_meaning}</div>", unsafe_allow_html=True)

    c3, c4 = st.columns(2)

    with c3:
        n_delta, n_cls = compute_delta_str("avg_nitrogen_mg_kg", " mg/kg", 1)
        curr_n = float(df["avg_nitrogen_mg_kg"].iloc[-1])
        st.markdown(
            f"<div class='ember-card' style='margin-bottom:6px;'>"
            f"<div class='ember-kpi-label'>{tr('Macronutrient Levels: Nitrogen, Phosphorus, Potassium', 'Hàm lượng Dinh dưỡng Đa lượng N - P - K')}</div>"
            f"<div class='ember-kpi-value'>{curr_n:.1f} mg/kg N</div>"
            f"<div class='ember-kpi-delta'><span class='{n_cls}'>{n_delta}</span> <span class='delta-muted'>{tr('vs 1 hour ago', 'so với 1 giờ trước')}</span></div>"
            f"</div>",
            unsafe_allow_html=True,
        )
        fig3 = go.Figure()
        fig3.add_trace(go.Scatter(x=x_time, y=df["avg_nitrogen_mg_kg"], name="Nitrogen", mode="lines", line=dict(color="rgb(59, 130, 246)", width=2.4, shape="spline")))
        fig3.add_trace(go.Scatter(x=x_time, y=df["avg_potassium_mg_kg"], name="Potassium", mode="lines", line=dict(color="rgb(168, 85, 247)", width=2.0, shape="spline")))
        fig3.add_trace(go.Scatter(x=x_time, y=df["avg_phosphorus_mg_kg"], name="Phosphorus", mode="lines", line=dict(color="rgb(16, 185, 129)", width=2.0, shape="spline")))
        fig3.update_layout(
            height=260,
            margin=dict(l=46, r=24, t=38, b=40),
            paper_bgcolor="rgb(21, 23, 28)",
            plot_bgcolor="rgb(21, 23, 28)",
            font=dict(color="rgb(160, 168, 182)", size=11),
            xaxis=dict(showgrid=False, automargin=True, nticks=6),
            yaxis=dict(gridcolor="rgb(33, 36, 44)", automargin=True, title="mg/kg"),
            legend=dict(orientation="h", y=1.14, x=0),
        )
        st.plotly_chart(fig3, key="plotly_chart_npk", width="stretch", config={"displayModeBar": False})
        n_meaning = tr(
            "What this means: Gradual decline shows healthy root nutrient uptake during daylight. A sudden drop indicates heavy rain or over-watering is washing nitrogen deeper underground.",
            "Ý nghĩa thông số: Đường biểu đồ giảm nhẹ đều đặn thể hiện cây đang hấp thụ dinh dưỡng tốt vào ban ngày. Nếu giảm đột ngột là do mưa lớn hoặc tưới quá đẫm làm rửa trôi phân bón.",
        )
        st.markdown(f"<div class='ember-note'>{n_meaning}</div>", unsafe_allow_html=True)

    with c4:
        h_delta, h_cls = compute_delta_str("avg_crop_health_pct", "%", 1)
        curr_h = float(df["avg_crop_health_pct"].iloc[-1])
        st.markdown(
            f"<div class='ember-card' style='margin-bottom:6px;'>"
            f"<div class='ember-kpi-label'>{tr('Crop Health & Fungal Disease Risk', 'Sức khỏe Cây trồng & Nguy cơ Bệnh nấm')}</div>"
            f"<div class='ember-kpi-value'>{curr_h:.1f}%</div>"
            f"<div class='ember-kpi-delta'><span class='{h_cls}'>{h_delta}</span> <span class='delta-muted'>{tr('vs 1 hour ago', 'so với 1 giờ trước')}</span></div>"
            f"</div>",
            unsafe_allow_html=True,
        )
        fig4 = go.Figure()
        fig4.add_trace(go.Scatter(x=x_time, y=df["avg_crop_health_pct"], name=tr("Crop Health %", "Sức khỏe cây %"), mode="lines", line=dict(color="rgb(16, 185, 129)", width=2.5, shape="spline")))
        fig4.add_trace(go.Scatter(x=x_time, y=df["avg_disease_risk_pct"], name=tr("Disease Risk %", "Nguy cơ nấm %"), mode="lines", line=dict(color="rgb(244, 63, 94)", width=2.0, dash="dot", shape="spline")))
        fig4.update_layout(
            height=260,
            margin=dict(l=46, r=24, t=38, b=40),
            paper_bgcolor="rgb(21, 23, 28)",
            plot_bgcolor="rgb(21, 23, 28)",
            font=dict(color="rgb(160, 168, 182)", size=11),
            xaxis=dict(showgrid=False, automargin=True, nticks=6),
            yaxis=dict(gridcolor="rgb(33, 36, 44)", automargin=True, title="%"),
            legend=dict(orientation="h", y=1.14, x=0),
        )
        st.plotly_chart(fig4, key="plotly_chart_health", width="stretch", config={"displayModeBar": False})
        h_meaning = tr(
            "What this means: When Disease Risk climbs above 35%, leaves have remained wet and humid for too long. Run ventilation fans or apply bio-fungicide to protect Crop Health.",
            "Ý nghĩa thông số: Khi đường Nguy cơ nấm tăng vượt 35%, bề mặt lá đang bị ướt và ẩm kéo dài. Hãy bật quạt thông gió hoặc phun chế phẩm sinh học để bảo vệ sức khỏe cây.",
        )
        st.markdown(f"<div class='ember-note'>{h_meaning}</div>", unsafe_allow_html=True)


def render_sensor_settings_page() -> None:
    farm: Farm = st.session_state.farm
    suite: AdaptiveSensorSuite = st.session_state.sensor_suite
    pol = farm.sampling_policy

    st.markdown(f"<div class='ember-section-title'>{tr('Sensor Sampling Schedule & Operating Cost', 'Cài đặt Chu kỳ Lấy mẫu Cảm biến & Chi phí Vận hành')}</div>", unsafe_allow_html=True)

    left_col, right_col = st.columns([1.15, 1.0])

    with left_col:
        st.markdown(f"<div class='ember-card'><div class='ember-section-title' style='margin-top:0;'>{tr('Day & Night Sampling Intervals', 'Chu kỳ đo theo khung giờ Sáng, Tối và Đêm')}</div>", unsafe_allow_html=True)
        mode_map = {
            "adaptive_diurnal": tr("Adaptive Schedule — Faster in morning and day, slower at night", "Lịch thích nghi — Đo nhanh ban ngày, giãn chu kỳ ban đêm"),
            "fixed_10min": tr("Fixed Schedule — Every 10 minutes all day and night", "Lịch cố định — Đo mỗi 10 phút suốt ngày đêm"),
        }
        sel_mode = st.selectbox(
            tr("Sampling Strategy", "Chế độ hoạt động cảm biến"),
            options=list(mode_map.keys()),
            index=0 if pol.mode == "adaptive_diurnal" else 1,
            format_func=lambda k: mode_map[k],
        )
        day_int = st.slider(
            tr("Morning & Daytime Interval: 06:00 to 18:00, in minutes", "Chu kỳ đo Ban ngày từ 06:00 đến 18:00, tính bằng phút"),
            min_value=5,
            max_value=30,
            value=int(pol.morning_day_interval_minutes),
            step=5,
            help=tr("Morning and daytime sunlight causes rapid changes in temperature and soil moisture, requiring frequent 10-minute readings.", "Buổi sáng và ban ngày nắng lên làm nhiệt độ và độ ẩm biến đổi nhanh, cần đo mỗi 10 phút để theo dõi sát."),
        )
        eve_int = st.slider(
            tr("Evening Transition Interval: 18:00 to 22:00, in minutes", "Chu kỳ đo Buổi tối từ 18:00 đến 22:00, tính bằng phút"),
            min_value=10,
            max_value=60,
            value=int(pol.evening_interval_minutes),
            step=10,
            help=tr("After sunset, plants stop transpiring and temperature cools gradually.", "Sau khi tắt nắng, cây giảm thoát hơi nước và nhiệt độ hạ dần đều."),
        )
        night_int = st.slider(
            tr("Nighttime Dormant Interval: 22:00 to 06:00, in minutes", "Chu kỳ đo Ban đêm từ 22:00 đến 06:00, tính bằng phút"),
            min_value=15,
            max_value=120,
            value=int(pol.night_interval_minutes),
            step=15,
            help=tr("At night, farm conditions are stable. Longer intervals save sensor battery and operating costs.", "Ban đêm môi trường ổn định, giãn chu kỳ đo lên 60 phút giúp tiết kiệm pin cảm biến và chi phí."),
        )
        if st.button(tr("Apply Sampling Schedule", "Lưu lịch lấy mẫu cảm biến"), type="primary", width="stretch"):
            farm.apply_action(
                "set_sampling_policy",
                {
                    "mode": sel_mode,
                    "morning_day_interval_minutes": day_int,
                    "evening_interval_minutes": eve_int,
                    "night_interval_minutes": night_int,
                },
            )
            st.rerun()
        st.markdown("</div>", unsafe_allow_html=True)

        st.markdown(f"<div class='ember-card'><div class='ember-section-title' style='margin-top:0;'>{tr('Sensor Reliability & Fault Simulation', 'Giả lập Độ tin cậy & Lỗi Cảm biến')}</div>", unsafe_allow_html=True)
        z_target = st.selectbox(tr("Select Plot Sensor Node", "Chọn nút cảm biến tại phân khu"), options=list(farm.zones.keys()))
        fault_labels = {
            "none": tr("Normal Operation — Accurate readings", "Hoạt động bình thường — Tín hiệu chuẩn"),
            "dropout": tr("Signal Dropout — Sensor temporarily disconnects", "Mất kết nối — Cảm biến mất tín hiệu tạm thời"),
            "spike": tr("Sudden Spike — Abnormal reading jump", "Nhiễu đột biến — Số đo nhảy vọt bất thường"),
            "stuck": tr("Frozen Reading — Sensor stuck at old value", "Kẹt số đo — Cảm biến đứng yên ở giá trị cũ"),
            "high_noise": tr("High Interference — Fluctuating noisy signal", "Nhiễu cao — Tín hiệu dao động mạnh"),
        }
        f_mode = st.selectbox(tr("Simulated Condition", "Tình trạng cảm biến muốn thử nghiệm"), options=list(fault_labels.keys()), format_func=lambda k: fault_labels[k])
        if st.button(tr("Apply Sensor Condition", "Áp dụng trạng thái cảm biến"), width="stretch"):
            suite.set_zone_fault(z_target, f_mode, magnitude=12.0)
            advance_simulation_tick(dt_minutes=10)
            st.rerun()
        st.markdown("</div>", unsafe_allow_html=True)

    with right_col:
        econ = compute_adaptive_sampling_economics(
            num_zones=len(farm.zones),
            morning_interval_min=day_int,
            evening_interval_min=eve_int,
            night_interval_min=night_int,
            morning_hours=12.0,
            evening_hours=4.0,
            night_hours=8.0,
        )
        k1, k2 = st.columns(2)
        with k1:
            st.markdown(
                render_kpi_card(
                    tr("Daily Readings per Plot", "Số lần đo mỗi ngày"),
                    f"{econ['adaptive_samples_per_zone_day']}",
                    f"-{econ['fixed_10m_samples_per_zone_day'] - econ['adaptive_samples_per_zone_day']} ↓",
                    "delta-pos",
                    tr("vs 144 fixed readings", "so với 144 lần đo cố định"),
                ),
                unsafe_allow_html=True,
            )
        with k2:
            st.markdown(
                render_kpi_card(
                    tr("Battery & Operating Cost Saved", "Tiết kiệm Pin & Chi phí"),
                    f"{econ['bandwidth_and_battery_saved_pct']:.1f}%",
                    f"${econ['iaas_always_on_pod_monthly_usd'] - econ['faas_adaptive_monthly_usd']:.2f}/mo",
                    "delta-pos",
                    tr("estimated monthly savings", "tiết kiệm ước tính mỗi tháng"),
                ),
                unsafe_allow_html=True,
            )

        hours_24 = list(range(24))
        cadence_vals = [day_int if 6 <= h < 18 else (eve_int if 18 <= h < 22 else night_int) for h in hours_24]
        fig_s = go.Figure()
        fig_s.add_trace(
            go.Bar(
                x=[f"{h:02d}:00" for h in hours_24],
                y=[60.0 / v for v in cadence_vals],
                name=tr("Readings per Hour", "Số lần đo mỗi giờ"),
                marker_color=["rgb(16, 185, 129)" if 6 <= h < 18 else ("rgb(245, 158, 11)" if 18 <= h < 22 else "rgb(59, 130, 246)") for h in hours_24],
            )
        )
        fig_s.update_layout(
            height=260,
            margin=dict(l=42, r=20, t=22, b=38),
            paper_bgcolor="rgb(21, 23, 28)",
            plot_bgcolor="rgb(21, 23, 28)",
            font=dict(color="rgb(160, 168, 182)", size=11),
            xaxis=dict(showgrid=False, automargin=True, nticks=8, title=tr("Hour of Day", "Giờ trong ngày")),
            yaxis=dict(gridcolor="rgb(33, 36, 44)", automargin=True, title=tr("Readings / Hour", "Số lần đo / Giờ")),
        )
        st.plotly_chart(fig_s, key="plotly_sensor_cadence", width="stretch", config={"displayModeBar": False})
        st.markdown(
            f"<div class='ember-note'><strong>{tr('Cost & Efficiency Summary', 'Tóm tắt Hiệu quả Chi phí')}:</strong> "
            f"{tr('Taking 6 readings per hour during daylight captures every temperature and moisture shift, while slowing to 1-2 readings per hour at night cuts unnecessary sensor activity by nearly 40%.', 'Đo 6 lần mỗi giờ vào ban ngày giúp bắt kịp mọi biến động nắng nóng và độ ẩm, trong khi giảm xuống 1-2 lần mỗi giờ vào ban đêm giúp cắt giảm gần 40% hao phí pin và chi phí vận hành.')}</div>",
            unsafe_allow_html=True,
        )


def render_map_generator_page() -> None:
    farm: Farm = st.session_state.farm
    st.markdown(f"<div class='ember-section-title'>{tr('Farm Map Generator & CSV Editor', 'Trình Tạo Bản đồ Nông trại & Chỉnh sửa CSV')}</div>", unsafe_allow_html=True)

    col1, col2 = st.columns(2)
    with col1:
        st.markdown(f"<div class='ember-card'><div class='ember-section-title' style='margin-top:0;'>{tr('Load Preset Map or Upload CSV', 'Chọn Bản đồ Mẫu hoặc Tải file CSV lên')}</div>", unsafe_allow_html=True)
        preset_maps = {
            "default_farm_map.csv": tr("Standard 6-Plot Mixed Farm — 2x3 Grid", "Nông trại Đa canh 6 Phân khu Chuẩn — Lưới 2x3"),
            "highland_terraced_farm.csv": tr("Terraced Hillside Farm — 3x3 Sloped Grid", "Nông trại Bậc thang Đồi dốc — Lưới 3x3"),
            "greenhouse_hydro_farm.csv": tr("High-Tech Hydroponic Greenhouse — 2x4 Grid", "Nhà kính Thủy canh Công nghệ cao — Lưới 2x4"),
        }
        chosen_preset = st.selectbox(tr("Built-in Farm Layouts", "Bản đồ mẫu tích hợp sẵn"), options=list(preset_maps.keys()), format_func=lambda k: preset_maps[k])
        if st.button(tr("Load Selected Layout", "Nạp bản đồ mẫu đã chọn"), type="primary", width="stretch"):
            p_path = ROOT_DIR / "config" / "maps" / chosen_preset
            specs = load_map_from_csv(p_path)
            reload_farm_with_specs(specs)
            st.rerun()

        uploaded = st.file_uploader(tr("Or upload your own .csv map file", "Hoặc tải tệp bản đồ .csv từ máy tính của bạn"), type=["csv"])
        if uploaded is not None:
            raw_text = uploaded.getvalue().decode("utf-8")
            parsed_specs, errors = parse_map_csv_text(raw_text)
            if errors:
                for e in errors:
                    st.error(e)
            elif st.button(tr("Apply Uploaded CSV Map", "Áp dụng tệp CSV vừa tải lên"), width="stretch"):
                reload_farm_with_specs(parsed_specs)
                st.rerun()
        st.markdown("</div>", unsafe_allow_html=True)

    with col2:
        st.markdown(f"<div class='ember-card'><div class='ember-section-title' style='margin-top:0;'>{tr('Generate Custom Grid Layout', 'Tạo Bản đồ Lưới Tùy chỉnh')}</div>", unsafe_allow_html=True)
        g_col1, g_col2 = st.columns(2)
        with g_col1:
            n_rows = st.number_input(tr("Number of Rows", "Số hàng ngang"), min_value=1, max_value=6, value=2)
            base_area = st.number_input(tr("Plot Area in m²", "Diện tích mỗi ô m²"), min_value=50.0, max_value=2000.0, value=250.0, step=50.0)
        with g_col2:
            n_cols = st.number_input(tr("Number of Columns", "Số cột dọc"), min_value=1, max_value=6, value=3)
            slope_val = st.number_input(tr("Terrain Slope in Degrees", "Độ dốc địa hình"), min_value=0.0, max_value=25.0, value=2.5, step=0.5)

        if st.button(tr("Generate New Grid Map", "Khởi tạo Bản đồ Lưới mới"), type="primary", width="stretch"):
            new_specs = generate_custom_grid_map(
                rows=int(n_rows),
                cols=int(n_cols),
                default_crop="Diverse",
                default_soil="diverse",
                area_m2=float(base_area),
                base_elevation_m=15.0,
                slope_deg=float(slope_val),
            )
            reload_farm_with_specs(new_specs)
            st.rerun()
        st.markdown("</div>", unsafe_allow_html=True)

    st.markdown(f"<div class='ember-section-title'>{tr('Customize Plot Parameters & Download CSV', 'Bảng Chỉnh sửa Thông số Phân khu & Tải file CSV')}</div>", unsafe_allow_html=True)
    current_specs = [
        ZoneSpec(
            zone_id=z.zone_id,
            zone_name=z.zone_name,
            row=z.row,
            col=z.col,
            crop_type=z.crop.crop_type,
            soil_type=z.soil.soil_type,
            area_m2=z.area_m2,
            elevation_m=z.elevation_m,
            slope_deg=z.slope_deg,
            initial_moisture_pct=z.soil.moisture_pct,
            initial_ph=z.nutrient.ph,
            initial_n_mg_kg=z.nutrient.nitrogen_mg_kg,
            initial_p_mg_kg=z.nutrient.phosphorus_mg_kg,
            initial_k_mg_kg=z.nutrient.potassium_mg_kg,
            shade_pct=z.actuators.shade_pct,
            rain_cover_pct=z.actuators.rain_cover_pct,
            mulch_active=z.actuators.mulch_active,
            irrigation_method=z.actuators.irrigation_method,
        )
        for z in farm.zones.values()
    ]
    df_specs = pd.DataFrame([s.to_dict() for s in current_specs])
    edited_df = st.data_editor(
        df_specs,
        width="stretch",
        num_rows="dynamic",
        column_config={
            "crop_type": st.column_config.SelectboxColumn(tr("Crop", "Cây trồng"), options=list(CROP_PROFILES.keys()), required=True),
            "soil_type": st.column_config.SelectboxColumn(tr("Soil", "Loại đất"), options=list(SOIL_HYDRAULIC_TABLE.keys()), required=True),
            "irrigation_method": st.column_config.SelectboxColumn(tr("Irrigation", "Kiểu tưới"), options=list(IRRIGATION_EFFICIENCY.keys()), required=True),
        },
    )

    act_c1, act_c2 = st.columns(2)
    with act_c1:
        if st.button(tr("Apply Edited Table to Live Farm", "Áp dụng bảng đã chỉnh sửa vào Nông trại"), type="primary", width="stretch"):
            csv_buf = edited_df.to_csv(index=False)
            parsed_specs, errs = parse_map_csv_text(csv_buf)
            if not errs and parsed_specs:
                reload_farm_with_specs(parsed_specs)
                st.rerun()
    with act_c2:
        csv_download = edited_df.to_csv(index=False)
        st.download_button(
            label=tr("Download Farm Map .CSV", "Tải bản đồ .CSV về máy"),
            data=csv_download,
            file_name="custom_farm_map.csv",
            mime="text/csv",
            width="stretch",
        )


def render_sidebar() -> str:
    farm: Farm = st.session_state.farm
    with st.sidebar:
        st.markdown(
            f"<div style='display:flex; align-items:center; gap:10px; padding:4px 0 14px 0; border-bottom:1px solid rgb(36,39,48); margin-bottom:12px;'>"
            f"{BRAND_SVG}<span style='font-size:17px; font-weight:700; color:rgb(244,245,247);'>Virtual Farm Lab</span>"
            f"</div>",
            unsafe_allow_html=True,
        )

        st.markdown(f"<div style='font-size:11.5px; font-weight:600; color:rgb(110,118,132); text-transform:uppercase; letter-spacing:0.5px; margin-bottom:6px;'>{tr('Navigation', 'Điều hướng')}</div>", unsafe_allow_html=True)
        nav_items = {
            "overview": tr("1. Overview", "1. Tổng quan"),
            "controls": tr("2. Farm Controls", "2. Điều khiển nông trại"),
            "charts": tr("3. Charts & Trends", "3. Biểu đồ phân tích"),
            "sensors": tr("4. Sensor Settings", "4. Cài đặt cảm biến"),
            "map_gen": tr("5. Map Generator", "5. Tạo bản đồ"),
        }
        selected_page = st.radio(
            label="Navigation",
            options=list(nav_items.keys()),
            format_func=lambda k: nav_items[k],
            label_visibility="collapsed",
        )

        st.markdown(f"<div style='border-top:1px solid rgb(36,39,48); margin:14px 0 10px 0; padding-top:12px; font-size:11.5px; font-weight:600; color:rgb(110,118,132); text-transform:uppercase; letter-spacing:0.5px;'>{tr('Weather Environment', 'Kịch bản Thời tiết')}</div>", unsafe_allow_html=True)

        scen_keys = list(SCENARIO_CATALOG.keys())
        lang = st.session_state.get("lang", "en")
        scen_labels = {k: SCENARIO_CATALOG[k][lang]["title"] for k in scen_keys}
        cur_idx = scen_keys.index(farm.scenario.id) if farm.scenario.id in scen_keys else 0
        chosen_scen = st.selectbox(
            tr("Select Regional Weather", "Chọn vùng khí hậu"),
            options=scen_keys,
            index=cur_idx,
            format_func=lambda k: scen_labels[k],
            help=tr("Switch the active weather pattern. Read the environment summary card below to see regional characteristics.", "Chuyển đổi kiểu thời tiết. Xem hộp thông tin bên dưới để biết đặc trưng vùng miền và tác động."),
        )
        if chosen_scen != farm.scenario.id:
            farm.apply_action("set_scenario", {"scenario_id": chosen_scen})
            advance_simulation_tick(dt_minutes=10)
            st.rerun()

        s_info = SCENARIO_CATALOG[chosen_scen][lang]
        st.markdown(
            f"<div class='ember-scenario-box'>"
            f"<div><strong>{tr('Region', 'Vùng đặc trưng')}:</strong> {s_info['region']}</div>"
            f"<div><strong>{tr('Characteristics', 'Đặc điểm')}:</strong> {s_info['climate']}</div>"
            f"<div><strong>{tr('Farm Impact', 'Tác động')}:</strong> {s_info['impact']}</div>"
            f"</div>",
            unsafe_allow_html=True,
        )

        st.markdown(f"<div style='border-top:1px solid rgb(36,39,48); margin:12px 0 10px 0; padding-top:12px; font-size:11.5px; font-weight:600; color:rgb(110,118,132); text-transform:uppercase; letter-spacing:0.5px;'>{tr('Simulation Stepping', 'Tiến trình Mô phỏng')}</div>", unsafe_allow_html=True)

        s_col1, s_col2 = st.columns(2)
        with s_col1:
            if st.button(tr("+10 Min", "+10 Phút"), width="stretch", help=tr("Advance simulation by 10 minutes.", "Tiến thời gian mô phỏng thêm 10 phút.")):
                advance_simulation_tick(dt_minutes=10)
            if st.button(tr("+6 Hours", "+6 Giờ"), width="stretch", help=tr("Fast-forward 6 hours.", "Tua nhanh 6 giờ liên tiếp.")):
                for _ in range(36):
                    advance_simulation_tick(dt_minutes=10)
        with s_col2:
            if st.button(tr("+1 Hour", "+1 Giờ"), width="stretch", help=tr("Advance simulation by 1 hour.", "Tiến thời gian mô phỏng thêm 1 giờ.")):
                for _ in range(6):
                    advance_simulation_tick(dt_minutes=10)
            if st.button(tr("+1 Day", "+1 Ngày"), width="stretch", help=tr("Simulate a full 24-hour cycle.", "Mô phỏng trọn vẹn 1 ngày đêm 24 giờ.")):
                for _ in range(144):
                    advance_simulation_tick(dt_minutes=10)

        auto_val = st.toggle(
            tr("Auto-Run Simulation", "Tự động chạy liên tục"),
            value=st.session_state.auto_run,
            help=tr("Continuously advances simulation time without page flicker.", "Tự động chạy mô phỏng liên tục mượt mà không nháy trang."),
        )
        st.session_state.auto_run = auto_val
        if auto_val:
            st.markdown(f"<div style='padding:2px 0 8px 2px;'><span class='running-shimmer'>{tr('Running', 'Đang chạy')}</span></div>", unsafe_allow_html=True)

        st.markdown(f"<div style='border-top:1px solid rgb(36,39,48); margin:10px 0 8px 0; padding-top:10px; font-size:11.5px; font-weight:600; color:rgb(110,118,132); text-transform:uppercase; letter-spacing:0.5px;'>{tr('Quick Actions', 'Thao tác Nhanh')}</div>", unsafe_allow_html=True)
        q_col1, q_col2 = st.columns(2)
        with q_col1:
            if st.button(tr("Water All", "Tưới toàn bộ"), width="stretch", help=tr("Apply 400 Liters of drip irrigation to every plot immediately.", "Tưới nhỏ giọt ngay 400 Lít nước cho từng phân khu.")):
                farm.apply_action("irrigate", {"liters": 400.0, "method": "drip"}, "ALL")
                advance_simulation_tick(dt_minutes=10)
            if st.button(tr("Shade 60%", "Che nắng 60%"), width="stretch", help=tr("Deploy overhead shade nets to 60% across all plots to cool leaves.", "Kéo lưới che nắng mức 60% cho toàn bộ phân khu để hạ nhiệt lá.")):
                farm.apply_action("set_shade", {"shade_pct": 60.0}, "ALL")
                advance_simulation_tick(dt_minutes=10)
        with q_col2:
            if st.button(tr("Feed NPK", "Bón phân NPK"), width="stretch", help=tr("Apply balanced 20-20-20 NPK nutrients to all plots.", "Bón phân NPK cân bằng 20-20-20 cho toàn nông trại.")):
                farm.apply_action("fertilize_preset", {"preset_id": "npk_balanced"}, "ALL")
                advance_simulation_tick(dt_minutes=10)
            if st.button(tr("Reset Farm", "Đặt lại"), width="stretch", help=tr("Reset the farm simulation back to its clean initial baseline.", "Khôi phục nông trại về trạng thái khởi đầu tiêu chuẩn.")):
                st.session_state.clear()
                st.rerun()

    return selected_page


def render_workspace_body(active_page: str) -> None:
    render_top_header_and_guide(active_page)
    if active_page == "overview":
        render_overview_page()
    elif active_page == "controls":
        render_controls_page()
    elif active_page == "charts":
        render_charts_page()
    elif active_page == "sensors":
        render_sensor_settings_page()
    elif active_page == "map_gen":
        render_map_generator_page()


@st.fragment(run_every="1.4s")
def render_auto_running_workspace(active_page: str) -> None:
    if st.session_state.get("auto_run", False):
        advance_simulation_tick(dt_minutes=10)
    render_workspace_body(active_page)


def main() -> None:
    st.set_page_config(
        page_title="Virtual Farm Lab",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    st.markdown(EMBER_DARK_CSS, unsafe_allow_html=True)
    init_session_state()

    active_page = render_sidebar()
    if st.session_state.get("auto_run", False):
        render_auto_running_workspace(active_page)
    else:
        render_workspace_body(active_page)

# Khởi tạo trạng thái lưu dữ liệu và nút bấm
if "history" not in st.session_state:
    st.session_state.history = []
if "is_watering" not in st.session_state:
    st.session_state.is_watering = False

if __name__ == "__main__":
    main()
