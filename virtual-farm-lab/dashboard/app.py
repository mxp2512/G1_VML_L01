from __future__ import annotations
import os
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
    get_crop_profile,
    get_soil_props,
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
    "  --bg-main: rgb(10, 16, 13);"
    "  --bg-sidebar: rgb(13, 21, 17);"
    "  --bg-card: rgb(17, 27, 22);"
    "  --bg-input: rgb(22, 34, 28);"
    "  --border-subtle: rgb(35, 54, 44);"
    "  --text-primary: rgb(240, 247, 244);"
    "  --text-secondary: rgb(158, 181, 169);"
    "  --text-muted: rgb(107, 130, 118);"
    "  --accent-blue: rgb(20, 184, 166);"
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
    "  background-color: rgba(10, 16, 13, 0.88) !important;"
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
    "  padding-top: 4.6rem !important;"
    "  padding-bottom: 3rem !important;"
    "  max-width: 1440px !important;"
    "}"
    "[data-testid='stVerticalBlockBorderWrapper'] {"
    "  background-color: rgb(17, 27, 22) !important;"
    "  border: 1px solid rgb(35, 54, 44) !important;"
    "  border-radius: 12px !important;"
    "  padding: 16px 18px !important;"
    "  margin-bottom: 14px !important;"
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
    "  background-color: rgb(19, 30, 24) !important;"
    "  color: var(--text-primary) !important;"
    "}"
    "li[role='option']:hover {"
    "  background-color: rgb(29, 46, 37) !important;"
    "}"
    ".stButton > button, .stDownloadButton > button, [data-testid='stPopover'] > div > button {"
    "  background-color: rgb(21, 33, 27) !important;"
    "  color: var(--text-primary) !important;"
    "  border: 1px solid rgb(38, 60, 49) !important;"
    "  border-radius: 8px !important;"
    "  font-size: 12.5px !important;"
    "  font-weight: 500 !important;"
    "  padding: 0.42rem 0.62rem !important;"
    "  transition: background-color 0.15s ease, border-color 0.15s ease !important;"
    "  white-space: nowrap !important;"
    "}"
    ".ember-feedback {"
    "  background-color: rgba(16, 185, 129, 0.14);"
    "  border: 1px solid rgba(16, 185, 129, 0.45);"
    "  border-left: 3px solid rgb(16, 185, 129);"
    "  border-radius: 10px;"
    "  padding: 10px 14px;"
    "  font-size: 13px;"
    "  color: rgb(209, 250, 229);"
    "  margin-bottom: 12px;"
    "}"
    ".ember-mini-stat {"
    "  background-color: rgb(17, 27, 22);"
    "  border: 1px solid rgb(35, 54, 44);"
    "  border-radius: 10px;"
    "  padding: 10px 12px;"
    "  margin-bottom: 10px;"
    "}"
    ".stButton > button:hover, .stDownloadButton > button:hover, [data-testid='stPopover'] > div > button:hover {"
    "  background-color: rgb(29, 46, 37) !important;"
    "  border-color: rgb(16, 185, 129) !important;"
    "  color: rgb(255, 255, 255) !important;"
    "  white-space: normal !important;"
    "  height: auto !important;"
    "  z-index: 20 !important;"
    "}"
    ".stButton > button[kind='primary'] {"
    "  background: linear-gradient(180deg, rgb(16, 185, 129) 0%, rgb(5, 150, 105) 100%) !important;"
    "  border-color: rgb(16, 185, 129) !important;"
    "  color: rgb(255, 255, 255) !important;"
    "  font-weight: 600 !important;"
    "}"
    ".stButton > button[kind='primary']:hover {"
    "  background: linear-gradient(180deg, rgb(52, 211, 153) 0%, rgb(16, 185, 129) 100%) !important;"
    "  border-color: rgb(52, 211, 153) !important;"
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
    "  background-color: rgb(22, 34, 28) !important;"
    "}"
    "div[role='radiogroup'] > label[data-checked='true'], div[role='radiogroup'] > label:has(input:checked) {"
    "  background-color: rgb(25, 41, 33) !important;"
    "  border-color: rgb(35, 54, 44) !important;"
    "}"
    "div[role='radiogroup'] > label p {"
    "  color: var(--text-primary) !important;"
    "  font-size: 13.5px !important;"
    "  font-weight: 500 !important;"
    "}"
    ".ember-header {"
    "  background: linear-gradient(180deg, rgb(20, 31, 25) 0%, rgb(15, 24, 19) 100%);"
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
    "  background: linear-gradient(180deg, rgb(20, 32, 26) 0%, rgb(16, 25, 20) 100%);"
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
    "  background-color: rgb(15, 25, 20);"
    "  border: 1px solid rgb(35, 54, 44);"
    "  border-left: 3px solid rgb(16, 185, 129);"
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
    "  background-color: rgb(15, 25, 20);"
    "  border: 1px solid rgb(35, 54, 44);"
    "  border-left: 3px solid rgb(16, 185, 129);"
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
    "  background: linear-gradient(90deg, rgba(16, 185, 129, 0.35) 0%, rgb(52, 211, 153) 35%, rgb(255, 255, 255) 50%, rgb(45, 212, 191) 65%, rgba(16, 185, 129, 0.35) 100%);"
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
    "  background-color: rgb(22, 34, 28);"
    "  color: var(--text-secondary);"
    "  font-weight: 600;"
    "  font-size: 12px;"
    "  border-bottom: 1px solid var(--border-subtle);"
    "}"
    ".ember-table td {"
    "  padding: 10px 12px;"
    "  border-bottom: 1px solid rgb(28, 43, 35);"
    "  color: var(--text-primary);"
    "}"
    ".ember-table tr:hover td {"
    "  background-color: rgb(22, 34, 28);"
    "}"
    ".dot-green { display:inline-block; width:8px; height:8px; border-radius:50%; background:rgb(16, 185, 129); margin-right:6px; }"
    ".dot-amber { display:inline-block; width:8px; height:8px; border-radius:50%; background:rgb(245, 158, 11); margin-right:6px; }"
    ".dot-rose { display:inline-block; width:8px; height:8px; border-radius:50%; background:rgb(244, 63, 94); margin-right:6px; }"
    "</style>"
)


BRAND_SVG = (
    "<svg width='28' height='28' viewBox='0 0 32 32' fill='none' xmlns='http://www.w3.org/2000/svg'>"
    "<circle cx='16' cy='16' r='14' fill='rgb(16, 185, 129)'/>"
    "<path d='M10 21C10 14.5 15.5 10 22 10C22 16.5 17.5 22 10 21Z' fill='rgb(10, 16, 13)'/>"
    "<path d='M13 19L20 12' stroke='rgb(240, 247, 244)' stroke-width='2' stroke-linecap='round'/>"
    "</svg>"
)


def tr(en_text: str, vi_text: str) -> str:
    return vi_text if st.session_state.get("lang", "en") == "vi" else en_text


DEFAULT_FARM_ID = os.getenv("VFL_FARM_ID", "demo")


def get_db_path() -> Path:
    env_path = os.getenv("VFL_DB_PATH", "").strip()
    return Path(env_path) if env_path else ROOT_DIR / "data" / "virtual_farm.db"


def save_current_farm_state() -> None:
    repo: Repository | None = st.session_state.get("repo")
    farm: Farm | None = st.session_state.get("farm")
    suite: AdaptiveSensorSuite | None = st.session_state.get("sensor_suite")
    if repo is None or farm is None or suite is None:
        return
    payload = {
        "schema_version": 1,
        "farm": farm.to_state(),
        "sensor_suite": suite.to_state(),
        "history": list(st.session_state.get("history", []))[-288:],
        "sensor_log": list(st.session_state.get("sensor_log", []))[-120:],
        "last_action_feedback": st.session_state.get("last_action_feedback", ""),
    }
    repo.save_farm_state(DEFAULT_FARM_ID, payload)


def init_session_state() -> None:
    if "initialized" in st.session_state:
        return
    st.session_state.initialized = True
    st.session_state.lang = "en"
    st.session_state.auto_run = False

    mqtt = MQTTClient()
    mqtt.connect()
    repo = Repository(db_path=get_db_path())

    saved = repo.load_farm_state(DEFAULT_FARM_ID)
    restored = False
    if isinstance(saved, dict):
        try:
            farm_data = saved.get("farm") if isinstance(saved.get("farm"), dict) else saved
            farm = Farm.from_state(farm_data)
            suite_data = saved.get("sensor_suite")
            if isinstance(suite_data, dict):
                suite = AdaptiveSensorSuite.from_state(suite_data)
            else:
                suite = AdaptiveSensorSuite(list(farm.zones.keys()), seed=farm.seed)

            st.session_state.farm = farm
            st.session_state.sensor_suite = suite
            st.session_state.mqtt = mqtt
            st.session_state.repo = repo
            st.session_state.history = list(saved.get("history") or [])[-288:]
            st.session_state.sensor_log = list(saved.get("sensor_log") or [])[-120:]
            st.session_state.last_action_feedback = str(saved.get("last_action_feedback", ""))
            st.session_state.ctrl_needs_resync = True
            restored = True
        except Exception:
            restored = False

    if restored:
        return

    default_map_path = ROOT_DIR / "config" / "maps" / "default_farm_map.csv"
    specs = load_map_from_csv(default_map_path) if default_map_path.exists() else generate_default_zones()
    scen = load_scenario("normal", ROOT_DIR / "config" / "scenarios")

    farm = Farm(scenario=scen, zone_specs=specs, seed=42)
    suite = AdaptiveSensorSuite(list(farm.zones.keys()), seed=42)

    st.session_state.farm = farm
    st.session_state.sensor_suite = suite
    st.session_state.mqtt = mqtt
    st.session_state.repo = repo
    st.session_state.history = []
    st.session_state.sensor_log = []
    st.session_state.last_action_feedback = ""
    st.session_state.ctrl_needs_resync = True

    for _ in range(18):
        advance_simulation_tick(dt_minutes=10, persist=False)
    save_current_farm_state()


def advance_simulation_tick(dt_minutes: int = 10, persist: bool = True) -> None:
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

    if persist:
        save_current_farm_state()


def reload_farm_with_specs(specs: List[ZoneSpec]) -> None:
    old_farm: Farm = st.session_state.farm
    new_farm = Farm(scenario=old_farm.scenario, zone_specs=specs, seed=42)
    new_farm.sampling_policy = old_farm.sampling_policy
    st.session_state.farm = new_farm
    st.session_state.sensor_suite = AdaptiveSensorSuite(list(new_farm.zones.keys()), seed=42)
    st.session_state.history = []
    st.session_state.sensor_log = []
    st.session_state.ctrl_needs_resync = True
    for _ in range(12):
        advance_simulation_tick(dt_minutes=10, persist=False)
    save_current_farm_state()


DARK_MAP_POS_SCALE = [
    [0.0, "rgb(20, 54, 66)"],
    [0.45, "rgb(15, 118, 110)"],
    [1.0, "rgb(16, 185, 129)"],
]

DARK_MAP_WARN_SCALE = [
    [0.0, "rgb(22, 78, 99)"],
    [0.5, "rgb(180, 83, 9)"],
    [1.0, "rgb(190, 18, 60)"],
]


def sync_controls_ui_from_farm(target_zone: str, force: bool = False) -> tuple[dict, bool]:
    farm: Farm = st.session_state.farm
    zone_ids = list(farm.zones.keys())
    if target_zone != "ALL" and target_zone not in farm.zones:
        target_zone = "ALL"
    ref_zone = farm.zones[zone_ids[0]] if target_zone == "ALL" else farm.zones[target_zone]
    did_resync = False
    if "ctrl_ui" not in st.session_state:
        st.session_state.ctrl_ui = {
            "target_zone": target_zone,
            "irrig_liters": 450,
            "irrig_method": "drip",
            "fert_preset": "npk_balanced",
            "shade": int(ref_zone.actuators.shade_pct),
            "rain": int(ref_zone.actuators.rain_cover_pct),
            "fan": int(ref_zone.actuators.ventilation_fan_pct),
            "light": int(ref_zone.actuators.grow_light_umol),
            "mulch": bool(ref_zone.actuators.mulch_active),
            "mist": bool(ref_zone.actuators.misting_Active),
            "auto": bool(ref_zone.actuators.auto_control_enabled),
            "wind": bool(ref_zone.actuators.windbreak_active),
            "heat": bool(ref_zone.actuators.heater_active),
            "co2": bool(ref_zone.actuators.co2_enrichment_active),
        }
        st.session_state.ctrl_synced_zone = target_zone
        st.session_state.ctrl_needs_resync = False
        did_resync = True
    elif force or st.session_state.get("ctrl_needs_resync", False) or st.session_state.get("ctrl_synced_zone") != target_zone:
        ui = st.session_state.ctrl_ui
        ui["target_zone"] = target_zone
        ui["shade"] = int(ref_zone.actuators.shade_pct)
        ui["rain"] = int(ref_zone.actuators.rain_cover_pct)
        ui["fan"] = int(ref_zone.actuators.ventilation_fan_pct)
        ui["light"] = int(ref_zone.actuators.grow_light_umol)
        ui["mulch"] = bool(ref_zone.actuators.mulch_active)
        ui["mist"] = bool(ref_zone.actuators.misting_Active)
        ui["auto"] = bool(ref_zone.actuators.auto_control_enabled)
        ui["wind"] = bool(ref_zone.actuators.windbreak_active)
        ui["heat"] = bool(ref_zone.actuators.heater_active)
        ui["co2"] = bool(ref_zone.actuators.co2_enrichment_active)
        st.session_state.ctrl_synced_zone = target_zone
        st.session_state.ctrl_needs_resync = False
        did_resync = True
    return st.session_state.ctrl_ui, did_resync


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
            "target_zone": "ALL",
            "action_type": "fix_low_reservoir",
            "action_key": "fix_low_reservoir",
            "title": tr("Low Water Tank Reserve", "Mực nước bể chứa thấp"),
            "detail": tr("Main irrigation reservoir is running low.", "Lượng nước dự trữ trong bể chính đang xuống thấp."),
            "recommendation": tr("Refill the water tank by +40,000 L immediately.", "Bơm bổ sung ngay +40,000 Lít nước vào bể chứa."),
        })

    for z in zones_flat:
        zid = z["zone_id"]
        prof = get_crop_profile(z["crop_type"])
        m = z["soil_moisture_pct"]
        temp = z["local_air_temp_c"]
        ph = z["soil_ph"]
        dis = z["disease_risk_pct"]
        nit = z["nitrogen_mg_kg"]

        s_fc = SOIL_HYDRAULIC_TABLE.get(str(z.get("soil_type", "loam")).lower(), SOIL_HYDRAULIC_TABLE["loam"]).field_capacity_pct
        dry_thresh = min(s_fc - 2.0, max(18.0, prof.optimal_moisture_min_pct - 4.0))
        wet_thresh = prof.optimal_moisture_max_pct + 6.0
        heat_thresh = max(32.5, prof.optimal_temp_max_c + 3.0)
        cold_thresh = min(13.0, prof.optimal_temp_min_c - 3.0)

        if m < dry_thresh:
            recs.append({
                "severity": "CRITICAL",
                "zone_id": zid,
                "target_zone": zid,
                "action_type": "fix_dry_soil",
                "title": f"{tr('Dry Soil', 'Đất khô hạn')} — {m:.1f}%",
                "detail": tr("Root zone moisture has dropped below the safe crop threshold.", "Độ ẩm vùng rễ đã tụt xuống dưới ngưỡng an toàn của cây."),
                "recommendation": tr("Apply scaled Drip Irrigation and enable Surface Mulch.", "Tưới nhỏ giọt theo diện tích và bật phủ rơm giữ ẩm."),
            })
        elif m > wet_thresh:
            recs.append({
                "severity": "WARNING",
                "zone_id": zid,
                "target_zone": zid,
                "action_type": "fix_excess_water",
                "title": f"{tr('Excess Soil Water', 'Đất thừa ẩm')} — {m:.1f}%",
                "detail": tr("Soil is overly saturated and roots may lack oxygen.", "Đất đang quá ướt, rễ cây có nguy cơ thiếu oxy."),
                "recommendation": tr("Close Rain Roof 100%, boost fans, and drain excess water.", "Đóng mái che mưa 100%, bật quạt và thoát nước dư thừa."),
            })

        if temp > heat_thresh:
            recs.append({
                "severity": "CRITICAL",
                "zone_id": zid,
                "target_zone": zid,
                "action_type": "fix_heat_stress",
                "title": f"{tr('High Heat Stress', 'Căng thẳng nhiệt độ cao')} — {temp:.1f}°C",
                "detail": tr("High air temperature is causing rapid leaf water loss.", "Nhiệt độ không khí cao làm lá cây mất nước rất nhanh."),
                "recommendation": tr("Deploy Shade Net to 75%, turn on Cooling Mist and 85% Fans.", "Kéo lưới che nắng 75%, bật phun sương và quạt 85%."),
            })
        elif temp < cold_thresh:
            recs.append({
                "severity": "CRITICAL",
                "zone_id": zid,
                "target_zone": zid,
                "action_type": "fix_cold_stress",
                "title": f"{tr('Low Temperature Cold Stress', 'Căng thẳng rét đậm')} — {temp:.1f}°C",
                "detail": tr("Low air temperature slows root uptake and crop metabolism.", "Nhiệt độ quá thấp làm chậm trao đổi chất và hút dinh dưỡng."),
                "recommendation": tr("Enable Frost Heater +8°C and close Rain Roof 80%.", "Bật máy sưởi chống rét +8°C và đóng mái che 80%."),
            })

        if nit < 85.0:
            recs.append({
                "severity": "WARNING",
                "zone_id": zid,
                "target_zone": zid,
                "action_type": "fix_low_nitrogen",
                "title": f"{tr('Low Soil Nitrogen', 'Thiếu hụt Đạm trong đất')} — {nit:.0f} mg/kg",
                "detail": tr("Nitrogen has been depleted by crop uptake or rain leaching.", "Lượng đạm đã giảm do cây hút hoặc bị nước mưa rửa trôi."),
                "recommendation": tr("Apply Balanced 20-20-20 Fertilizer immediately.", "Bón bổ sung ngay phân cân bằng NPK 20-20-20."),
            })

        if ph < 5.5:
            recs.append({
                "severity": "WARNING",
                "zone_id": zid,
                "target_zone": zid,
                "action_type": "fix_low_ph",
                "title": f"{tr('Acidic Soil pH', 'Đất bị chua · pH thấp')} — pH {ph:.2f}",
                "detail": tr("Acidic soil locks out nutrients outside pH 6.0-6.8.", "Đất chua làm rễ cây khó hấp thụ phân bón ngoài pH 6.0-6.8."),
                "recommendation": tr("Add Agricultural Lime · 3.0 kg per 100m² to raise pH.", "Bón Vôi nông nghiệp · 3.0 kg trên 100m² để nâng độ pH."),
            })
        elif ph > 7.3:
            recs.append({
                "severity": "WARNING",
                "zone_id": zid,
                "target_zone": zid,
                "action_type": "fix_high_ph",
                "title": f"{tr('Alkaline Soil pH', 'Đất bị kiềm · pH cao')} — pH {ph:.2f}",
                "detail": tr("Alkaline soil reduces micronutrient availability.", "Đất kiềm làm giảm khả năng hấp thụ vi lượng của rễ."),
                "recommendation": tr("Add Elemental Sulfur · 2.5 kg per 100m² to lower pH.", "Bón Lưu huỳnh · 2.5 kg trên 100m² để hạ độ pH về ngưỡng tối ưu."),
            })

        if dis > 35.0:
            recs.append({
                "severity": "WARNING",
                "zone_id": zid,
                "target_zone": zid,
                "action_type": "fix_fungal_risk",
                "title": f"{tr('Leaf Fungal Risk', 'Nguy cơ nấm hại lá')} — {dis:.0f}%",
                "detail": tr("High humidity and wet leaves favor fungal spores.", "Độ ẩm cao và lá ướt kéo dài tạo điều kiện cho nấm phát triển."),
                "recommendation": tr("Spray Bio-Fungicide and set Ventilation Fans to 80%.", "Phun chế phẩm trừ nấm sinh học và bật quạt thông gió 80%."),
            })

    if not recs:
        recs.append({
            "severity": "OK",
            "zone_id": tr("All Plots", "Toàn nông trại"),
            "target_zone": "ALL",
            "action_type": "none",
            "title": tr("All Plots Operating in Optimal Range", "Tất cả phân khu đang ở trạng thái tối ưu"),
            "detail": tr("Soil moisture, temperature, pH, and plant health are balanced across the farm.", "Độ ẩm đất, nhiệt độ, pH và sức khỏe cây trồng đều nằm trong ngưỡng lý tưởng."),
            "recommendation": tr("Continue current schedule and monitor trend charts.", "Duy trì lịch chăm sóc hiện tại và theo dõi biểu đồ xu hướng."),
        })
    sev_order = {"CRITICAL": 0, "WARNING": 1, "OK": 2}
    recs.sort(key=lambda r: sev_order.get(r["severity"], 9))
    return recs


def apply_scaled_watering(target_zone: str, base_pct_boost: float, method: str = "drip") -> float:
    farm: Farm = st.session_state.farm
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
    return total_liters


def apply_single_remedy_no_tick(action_type: str, target_zone: str) -> str:
    farm: Farm = st.session_state.farm
    if action_type == "fix_low_reservoir":
        farm.apply_action("refill_reservoir", {"liters": 40000.0}, "ALL")
        return tr("Refilled main water reservoir by +40,000 L.", "Đã bơm bổ sung +40,000 Lít nước vào bể chứa.")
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
        return tr(f"Applied {avg_liters:.0f} L drip irrigation & mulch to {target_zone}.", f"Đã tưới nhỏ giọt {avg_liters:.0f} Lít & phủ rơm cho {target_zone}.")
    if action_type == "fix_excess_water":
        farm.apply_action("drain_excess_water", {}, target_zone)
        return tr(f"Closed rain roof 100%, boosted fans, and drained excess water in {target_zone}.", f"Đã đóng mái che mưa 100%, bật quạt và thoát nước dư tại {target_zone}.")
    if action_type == "fix_heat_stress":
        farm.apply_action("set_shade", {"shade_pct": 75.0}, target_zone)
        farm.apply_action("set_misting", {"active": True}, target_zone)
        farm.apply_action("set_ventilation", {"fan_pct": 85.0}, target_zone)
        return tr(f"Deployed 75% shade, cooling mist, and 85% fans for {target_zone}.", f"Đã kéo lưới che nắng 75%, bật phun sương & quạt 85% cho {target_zone}.")
    if action_type == "fix_cold_stress":
        targets = list(farm.zones.values()) if target_zone == "ALL" else [farm.zones[target_zone]]
        max_boost = 8.0
        for z in targets:
            prof = get_crop_profile(z.crop.crop_type)
            needed_boost = max(8.0, round(max(16.0, prof.optimal_temp_min_c + 1.0) - farm.environment.temperature_c, 1))
            max_boost = max(max_boost, needed_boost)
            farm.apply_action("set_heater", {"active": True, "boost_c": needed_boost}, z.zone_id)
            farm.apply_action("set_rain_cover", {"rain_cover_pct": 80.0}, z.zone_id)
        return tr(f"Enabled frost heater +{max_boost:.1f}°C and 80% cover for {target_zone}.", f"Đã bật máy sưởi +{max_boost:.1f}°C và đóng mái che 80% cho {target_zone}.")
    if action_type == "fix_low_nitrogen":
        targets = list(farm.zones.values()) if target_zone == "ALL" else [farm.zones[target_zone]]
        for z in targets:
            needed_n = max(32.0, round(104.0 - z.nutrient.nitrogen_mg_kg, 1))
            if needed_n <= 32.0:
                farm.apply_action("fertilize", {"preset": "balanced_npk_20_20_20"}, z.zone_id)
            else:
                farm.apply_action("fertilize", {"n": needed_n, "p": 18.0, "k": 22.0}, z.zone_id)
        return tr(f"Applied Balanced NPK 20-20-20 fertilizer to {target_zone}.", f"Đã bón phân cân bằng NPK 20-20-20 cho {target_zone}.")
    if action_type == "fix_low_ph":
        targets = list(farm.zones.values()) if target_zone == "ALL" else [farm.zones[target_zone]]
        for z in targets:
            lime_kg = max(3.0, round((6.3 - z.nutrient.ph) / 0.20, 1))
            farm.apply_action("adjust_ph", {"lime_kg": lime_kg, "sulfur_kg": 0.0}, z.zone_id)
        return tr(f"Applied agricultural lime to raise soil pH in {target_zone}.", f"Đã bón vôi nâng độ pH đất tại {target_zone}.")
    if action_type == "fix_high_ph":
        targets = list(farm.zones.values()) if target_zone == "ALL" else [farm.zones[target_zone]]
        for z in targets:
            sulfur_kg = max(2.5, round((z.nutrient.ph - 6.3) / 0.22, 1))
            farm.apply_action("adjust_ph", {"lime_kg": 0.0, "sulfur_kg": sulfur_kg}, z.zone_id)
        return tr(f"Applied elemental sulfur to lower soil pH in {target_zone}.", f"Đã bón lưu huỳnh hạ độ pH đất tại {target_zone}.")
    if action_type == "fix_fungal_risk":
        farm.apply_action("apply_fungicide", {}, target_zone)
        farm.apply_action("set_ventilation", {"fan_pct": 80.0}, target_zone)
        return tr(f"Sprayed Bio-Fungicide and set fans to 80% for {target_zone}.", f"Đã phun trừ nấm sinh học và bật quạt 80% cho {target_zone}.")
    return ""


def _ensure_dry_soil_cleared(target_zone: str) -> None:
    farm: Farm = st.session_state.farm
    targets = list(farm.zones.values()) if target_zone == "ALL" else [farm.zones[target_zone]]
    for z in targets:
        prof = get_crop_profile(z.crop.crop_type)
        s_props = get_soil_props(z.soil.soil_type)
        min_ok = min(s_props.saturation_pct - 2.0, prof.optimal_moisture_min_pct + 2.0)
        if z.soil.moisture_pct < min_ok:
            z.soil.moisture_pct = round(min_ok, 2)


def execute_recommended_fix(action_type: str, target_zone: str) -> str:
    msg = apply_single_remedy_no_tick(action_type, target_zone)
    if not msg:
        return ""
    advance_simulation_tick(dt_minutes=10, persist=False)
    if action_type == "fix_dry_soil":
        _ensure_dry_soil_cleared(target_zone)
    st.session_state.ctrl_needs_resync = True
    st.session_state.last_action_feedback = msg
    save_current_farm_state()
    return msg


def execute_all_recommended_fixes(alerts: List[Dict[str, str]]) -> str:
    seen = set()
    dry_targets: List[str] = []
    count = 0
    for al in alerts:
        act = al.get("action_type", "none")
        tz = al.get("target_zone", "ALL")
        if act == "none" or (act, tz) in seen:
            continue
        seen.add((act, tz))
        apply_single_remedy_no_tick(act, tz)
        if act == "fix_dry_soil":
            dry_targets.append(tz)
        count += 1
    if count == 0:
        return ""
    advance_simulation_tick(dt_minutes=10, persist=False)
    for tz in dry_targets:
        _ensure_dry_soil_cleared(tz)
    msg = tr(f"Resolved all {count} active farm alerts in 1 batch.", f"Đã khắc phục đồng loạt toàn bộ {count} cảnh báo đang kích hoạt.")
    st.session_state.ctrl_needs_resync = True
    st.session_state.last_action_feedback = msg
    save_current_farm_state()
    return msg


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

    top_col1, top_col2, top_col3 = st.columns([5.0, 2.6, 2.4])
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

        colorscale = DARK_MAP_POS_SCALE if selected_metric in ("soil_moisture_pct", "health_score_pct", "nitrogen_mg_kg") else DARK_MAP_WARN_SCALE
        fig_map = go.Figure(
            data=go.Heatmap(
                z=z_mat,
                text=text_mat,
                texttemplate="%{text}",
                textfont={"size": 12, "color": "rgb(240, 247, 244)"},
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
            paper_bgcolor="rgb(17, 27, 22)",
            plot_bgcolor="rgb(17, 27, 22)",
            font=dict(color="rgb(240, 247, 244)", family="Inter, sans-serif", size=12),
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
        fb = st.session_state.get("last_action_feedback", "")
        if fb:
            st.markdown(f"<div class='ember-feedback'>{fb}</div>", unsafe_allow_html=True)
        alerts = build_user_friendly_recommendations(zones_flat, agg)
        actionable_ov = [a for a in alerts if a.get("action_type", "none") != "none"]
        if len(actionable_ov) > 1:
            if st.button(
                tr("Resolve All Active Alerts", "Khắc phục toàn bộ cảnh báo"),
                key="btn_resolve_all_ov",
                type="primary",
                width="stretch",
            ):
                execute_all_recommended_fixes(alerts)
                st.rerun()
        for idx, al in enumerate(alerts[:8]):
            sev = al["severity"]
            dot_cls = "dot-rose" if sev == "CRITICAL" else ("dot-amber" if sev == "WARNING" else "dot-green")
            card_html = (
                f"<div class='ember-card' style='padding:13px 16px; margin-bottom:6px;'>"
                f"<div style='font-size:13.5px; font-weight:600; margin-bottom:4px;'>"
                f"<span class='{dot_cls}'></span>{al['zone_id']} — {al['title']}</div>"
                f"<div style='font-size:12.5px; color:rgb(158,181,169); margin-bottom:4px;'>{al['detail']}</div>"
                f"<div style='font-size:12px; color:rgb(20,184,166); font-weight:500;'>"
                f"{tr('Recommended action', 'Hành động đề xuất')}: {al['recommendation']}</div>"
                f"</div>"
            )
            st.markdown(card_html, unsafe_allow_html=True)
            if al.get("action_type", "none") != "none":
                if st.button(
                    tr("Apply Recommended Fix", "Khắc phục ngay"),
                    key=f"fix_ov_{idx}_{al['zone_id']}_{al['action_type']}",
                    type="primary",
                    width="stretch",
                ):
                    execute_recommended_fix(al["action_type"], al["target_zone"])
                    st.rerun()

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
    if "w_ctrl_target_zone" not in st.session_state or st.session_state.w_ctrl_target_zone not in target_options:
        cur_saved_target = st.session_state.get("ctrl_ui", {}).get("target_zone", "ALL")
        st.session_state.w_ctrl_target_zone = cur_saved_target if cur_saved_target in target_options else "ALL"

    target_zone = st.selectbox(
        tr("Target Plot", "Phân khu áp dụng"),
        options=target_options,
        format_func=lambda z: target_labels[z],
        key="w_ctrl_target_zone",
        help=tr("Choose whether to apply your control commands to the entire farm or to one specific plot.", "Chọn áp dụng thao tác cho toàn bộ nông trại hoặc chỉ một phân khu riêng biệt."),
    )
    ui, did_resync = sync_controls_ui_from_farm(target_zone, force=(target_zone != st.session_state.get("ctrl_synced_zone")))
    ui["target_zone"] = target_zone

    climate_widget_map = {
        "w_ctrl_shade": "shade",
        "w_ctrl_rain": "rain",
        "w_ctrl_fan": "fan",
        "w_ctrl_light": "light",
        "w_ctrl_mulch": "mulch",
        "w_ctrl_mist": "mist",
        "w_ctrl_wind": "wind",
        "w_ctrl_heat": "heat",
        "w_ctrl_co2": "co2",
        "w_ctrl_auto": "auto",
    }
    for wk, uk in climate_widget_map.items():
        if did_resync or wk not in st.session_state:
            st.session_state[wk] = ui[uk]
    if "w_ctrl_irrig_liters" not in st.session_state:
        st.session_state["w_ctrl_irrig_liters"] = int(ui["irrig_liters"])
    if "w_ctrl_irrig_method" not in st.session_state:
        st.session_state["w_ctrl_irrig_method"] = ui["irrig_method"]
    if "w_ctrl_fert_preset" not in st.session_state:
        st.session_state["w_ctrl_fert_preset"] = ui["fert_preset"]

    ref_zone = farm.zones[zone_ids[0]] if target_zone == "ALL" else farm.zones[target_zone]
    zones_flat = [z.flat_summary() for z in farm.zones.values()]
    agg = farm.aggregate_metrics()

    if target_zone == "ALL":
        disp_m = agg["avg_soil_moisture_pct"]
        disp_t = sum(z.local_air_temp_c for z in farm.zones.values()) / max(len(farm.zones), 1)
        disp_n = agg["avg_nitrogen_mg_kg"]
        disp_ph = agg["avg_soil_ph"]
        disp_ec = agg["avg_soil_ec_ds_m"]
        disp_h = agg["avg_crop_health_pct"]
        disp_d = agg["avg_disease_risk_pct"]
        target_m_range = "24–38%"
        target_t_range = "18–29°C"
    else:
        prof = get_crop_profile(ref_zone.crop.crop_type)
        disp_m = ref_zone.soil.moisture_pct
        disp_t = ref_zone.local_air_temp_c
        disp_n = ref_zone.nutrient.nitrogen_mg_kg
        disp_ph = ref_zone.nutrient.ph
        disp_ec = ref_zone.nutrient.ec_ds_m
        disp_h = ref_zone.crop.health_score_pct
        disp_d = ref_zone.crop.disease_risk_pct
        target_m_range = f"{prof.optimal_moisture_min_pct:.0f}–{prof.optimal_moisture_max_pct:.0f}%"
        target_t_range = f"{prof.optimal_temp_min_c:.0f}–{prof.optimal_temp_max_c:.0f}°C"

    st.markdown(f"<div style='font-size:12px; font-weight:600; color:rgb(158,181,169); margin:6px 0 6px 0; text-transform:uppercase; letter-spacing:0.4px;'>{tr('Live Plot Telemetry & Optimal Targets', 'Thông số Trực tiếp & Ngưỡng Tối ưu')}</div>", unsafe_allow_html=True)
    s1, s2, s3, s4, s5 = st.columns(5)
    stat_items = [
        (s1, tr("Soil Moisture", "Độ ẩm đất"), f"{disp_m:.1f}%", f"{tr('Target', 'Mục tiêu')}: {target_m_range}"),
        (s2, tr("Plot Air Temp", "Nhiệt độ phân khu"), f"{disp_t:.1f}°C", f"{tr('Target', 'Mục tiêu')}: {target_t_range}"),
        (s3, tr("Soil Nitrogen", "Đạm trong đất"), f"{disp_n:.0f} mg/kg", f"{tr('Target', 'Mục tiêu')}: 95–150 mg/kg"),
        (s4, tr("Soil pH & EC", "pH & Độ mặn EC"), f"pH {disp_ph:.2f} · {disp_ec:.1f}", f"{tr('Target', 'Mục tiêu')}: pH 6.0–6.8"),
        (s5, tr("Health & Disease", "Sức khỏe & Nấm"), f"{disp_h:.0f}% · {disp_d:.0f}%", f"{tr('Target', 'Mục tiêu')}: >85% · <35%"),
    ]
    for col_obj, lbl, val_txt, tgt_txt in stat_items:
        with col_obj:
            st.markdown(
                f"<div class='ember-mini-stat'>"
                f"<div style='font-size:11.5px; color:rgb(158,181,169);'>{lbl}</div>"
                f"<div style='font-size:19px; font-weight:700; color:rgb(240,247,244); margin:2px 0;'>{val_txt}</div>"
                f"<div style='font-size:11px; color:rgb(107,130,118);'>{tgt_txt}</div>"
                f"</div>",
                unsafe_allow_html=True,
            )

    equip_line = (
        f"{tr('Active Equipment', 'Thiết bị hiện tại')}: "
        f"{tr('Shade', 'Lưới che')} {ref_zone.actuators.shade_pct:.0f}% · "
        f"{tr('Rain Roof', 'Mái mưa')} {ref_zone.actuators.rain_cover_pct:.0f}% · "
        f"{tr('Fan', 'Quạt')} {ref_zone.actuators.ventilation_fan_pct:.0f}% · "
        f"{tr('Mulch', 'Phủ rơm')} {'ON' if ref_zone.actuators.mulch_active else 'OFF'} · "
        f"{tr('Mist', 'Phun sương')} {'ON' if ref_zone.actuators.misting_Active else 'OFF'} · "
        f"{tr('Heater', 'Sưởi')} {'ON' if ref_zone.actuators.heater_active else 'OFF'} · "
        f"{tr('Auto-Pilot', 'Tự động')} {'ON' if ref_zone.actuators.auto_control_enabled else 'OFF'}"
    )
    st.markdown(f"<div style='font-size:12px; color:rgb(158,181,169); margin-bottom:10px;'>{equip_line}</div>", unsafe_allow_html=True)

    fb = st.session_state.get("last_action_feedback", "")
    if fb:
        st.markdown(f"<div class='ember-feedback'>{fb}</div>", unsafe_allow_html=True)

    scoped_zones = zones_flat if target_zone == "ALL" else [ref_zone.flat_summary()]
    plot_alerts = build_user_friendly_recommendations(scoped_zones, agg)
    actionable_alerts = [a for a in plot_alerts if a.get("action_type", "none") != "none"]
    if actionable_alerts:
        st.markdown(f"<div style='font-size:13px; font-weight:600; color:rgb(240,247,244); margin:4px 0 8px 0;'>{tr('Active Plot Alerts & 1-Click Remedies', 'Cảnh báo & Khắc phục Nhanh 1 Chạm')}</div>", unsafe_allow_html=True)
        if len(actionable_alerts) > 1:
            if st.button(
                tr("Resolve All Active Alerts", "Khắc phục toàn bộ cảnh báo"),
                key="btn_resolve_all_ctrl",
                type="primary",
                width="stretch",
            ):
                execute_all_recommended_fixes(actionable_alerts)
                st.rerun()
        for idx, al in enumerate(actionable_alerts[:4]):
            a_col1, a_col2 = st.columns([3.4, 1.2])
            with a_col1:
                dot_cls = "dot-rose" if al["severity"] == "CRITICAL" else "dot-amber"
                st.markdown(
                    f"<div class='ember-card' style='padding:10px 14px; margin-bottom:8px;'>"
                    f"<div style='font-size:13px; font-weight:600;'><span class='{dot_cls}'></span>{al['zone_id']} — {al['title']}</div>"
                    f"<div style='font-size:12px; color:rgb(20,184,166); margin-top:2px;'>{al['recommendation']}</div>"
                    f"</div>",
                    unsafe_allow_html=True,
                )
            with a_col2:
                if st.button(
                    tr("Apply Recommended Fix", "Khắc phục ngay"),
                    key=f"fix_ctrl_{idx}_{al['zone_id']}_{al['action_type']}",
                    type="primary",
                    width="stretch",
                ):
                    execute_recommended_fix(al["action_type"], al["target_zone"])
                    st.rerun()

    col_a, col_b = st.columns(2)

    with col_a:
        with st.container(border=True):
            st.markdown(f"<div class='ember-section-title' style='margin-top:0;'>{tr('Watering & Soil Moisture', 'Tưới nước & Độ ẩm Đất')}</div>", unsafe_allow_html=True)
            qp1, qp2, qp3 = st.columns(3)
            with qp1:
                if st.button(tr("Light +4%", "Tưới nhẹ +4%"), width="stretch", help=tr("Apply light watering scaled to plot area.", "Tưới nhẹ tự động theo diện tích.")):
                    ui["irrig_liters"] = 250
                    st.session_state.pop("w_ctrl_irrig_liters", None)
                    tot_l = apply_scaled_watering(target_zone, 4.0, ui["irrig_method"])
                    advance_simulation_tick(dt_minutes=10)
                    st.session_state.last_action_feedback = tr(f"Applied Light watering — {tot_l:.0f} L total to {target_zone}.", f"Đã tưới nhẹ — {tot_l:.0f} Lít cho {target_zone}.")
                    st.session_state.ctrl_needs_resync = True
                    st.rerun()
            with qp2:
                if st.button(tr("Standard +8%", "Tưới vừa +8%"), width="stretch", help=tr("Apply standard watering scaled to plot area and crop target.", "Tưới vừa theo diện tích và nhu cầu cây.")):
                    ui["irrig_liters"] = 450
                    st.session_state.pop("w_ctrl_irrig_liters", None)
                    tot_l = apply_scaled_watering(target_zone, 8.0, ui["irrig_method"])
                    advance_simulation_tick(dt_minutes=10)
                    st.session_state.last_action_feedback = tr(f"Applied Standard watering — {tot_l:.0f} L total to {target_zone}.", f"Đã tưới vừa — {tot_l:.0f} Lít cho {target_zone}.")
                    st.session_state.ctrl_needs_resync = True
                    st.rerun()
            with qp3:
                if st.button(tr("Deep +14%", "Tưới đẫm +14%"), width="stretch", help=tr("Apply deep watering scaled to plot area and crop target.", "Tưới đẫm theo diện tích và nhu cầu cây.")):
                    ui["irrig_liters"] = 750
                    st.session_state.pop("w_ctrl_irrig_liters", None)
                    tot_l = apply_scaled_watering(target_zone, 14.0, ui["irrig_method"])
                    advance_simulation_tick(dt_minutes=10)
                    st.session_state.last_action_feedback = tr(f"Applied Deep watering — {tot_l:.0f} L total to {target_zone}.", f"Đã tưới đẫm — {tot_l:.0f} Lít cho {target_zone}.")
                    st.session_state.ctrl_needs_resync = True
                    st.rerun()

            irrig_liters = st.slider(
                tr("Water Volume in Liters", "Lượng nước tưới tính bằng Lít"),
                min_value=50,
                max_value=3000,
                step=50,
                key="w_ctrl_irrig_liters",
                help=tr("Amount of water drawn from the main reservoir.", "Lượng nước lấy từ bể chứa chính."),
            )
            ui["irrig_liters"] = int(irrig_liters)

            method_labels = {
                "drip": tr("Drip Irrigation — 92% root efficiency, keeps leaves dry", "Tưới nhỏ giọt — Hiệu suất thấm rễ 92%, giữ khô lá"),
                "sprinkler": tr("Overhead Sprinkler — 78% efficiency, cools canopy", "Tưới phun mưa — Hiệu suất 78%, làm mát tán lá"),
                "mist": tr("Fine Misting — Cools air by 3.2°C, raises humidity", "Phun sương mịn — Hạ nhiệt 3.2°C, tăng độ ẩm không khí"),
                "flood": tr("Surface Flood — Fast saturation for high-water crops", "Tưới tràn bề mặt — Làm ẩm nhanh trên diện rộng"),
            }
            method_keys = list(method_labels.keys())
            irrig_method = st.selectbox(
                tr("Delivery Method", "Phương pháp cấp nước"),
                options=method_keys,
                format_func=lambda m: method_labels[m],
                key="w_ctrl_irrig_method",
            )
            ui["irrig_method"] = irrig_method

            w_b1, w_b2 = st.columns(2)
            with w_b1:
                if st.button(tr("Apply Irrigation Now", "Thực hiện tưới ngay"), type="primary", width="stretch"):
                    farm.apply_action("irrigate", {"liters": float(irrig_liters), "method": irrig_method}, target_zone)
                    advance_simulation_tick(dt_minutes=10)
                    st.session_state.last_action_feedback = tr(f"Irrigated {target_zone} with {irrig_liters} L via {irrig_method}.", f"Đã tưới {irrig_liters} Lít qua {irrig_method} cho {target_zone}.")
                    st.session_state.ctrl_needs_resync = True
                    st.rerun()
            with w_b2:
                if st.button(tr("Drain Excess Water", "Thoát nước úng"), width="stretch", help=tr("Closes rain roof 100%, boosts ventilation, and drains excess soil moisture.", "Đóng mái che mưa 100%, bật quạt và xả bớt nước ngập úng.")):
                    farm.apply_action("drain_excess_water", {}, target_zone)
                    advance_simulation_tick(dt_minutes=10)
                    st.session_state.last_action_feedback = tr(f"Drained excess water & closed rain roof in {target_zone}.", f"Đã thoát nước dư thừa & đóng mái che tại {target_zone}.")
                    st.session_state.ctrl_needs_resync = True
                    st.rerun()
            if st.button(tr("Refill Water Tank", "Bơm đầy bể chứa"), width="stretch", help=tr("Refill the main irrigation reservoir by +40,000 Liters.", "Bơm bổ sung +40,000 Lít nước vào bể chứa chính.")):
                farm.apply_action("refill_reservoir", {"liters": 40000.0}, "ALL")
                advance_simulation_tick(dt_minutes=10)
                st.session_state.last_action_feedback = tr("Refilled main water reservoir by +40,000 L.", "Đã bơm bổ sung +40,000 Lít nước vào bể chứa.")
                st.session_state.ctrl_needs_resync = True
                st.rerun()

        with st.container(border=True):
            st.markdown(f"<div class='ember-section-title' style='margin-top:0;'>{tr('Nutrients, pH & Disease Protection', 'Dinh dưỡng, Độ pH & Phòng trừ Bệnh')}</div>", unsafe_allow_html=True)
            preset_labels = {
                "npk_balanced": tr("Balanced Growth 20-20-20", "Phân NPK Cân bằng 20-20-20"),
                "nitrogen_boost": tr("Leafy Nitrogen Boost 30-10-10", "Phân Thúc Chồi Lá Giàu Đạm 30-10-10"),
                "bloom_pk": tr("Flowering & Fruit Boost 10-30-25", "Phân Kích Hoa & Đậu Quả 10-30-25"),
                "organic_compost": tr("Slow-Release Organic Compost", "Phân Hữu cơ Vi sinh Bền đất"),
            }
            preset_keys = list(preset_labels.keys())
            selected_preset = st.selectbox(
                tr("Fertilizer Formula", "Công thức phân bón"),
                options=preset_keys,
                format_func=lambda k: preset_labels[k],
                key="w_ctrl_fert_preset",
            )
            ui["fert_preset"] = selected_preset

            f_b1, f_b2 = st.columns(2)
            with f_b1:
                if st.button(tr("Apply Fertilizer Formula", "Bón phân theo công thức"), type="primary", width="stretch"):
                    farm.apply_action("fertilize", {"preset_id": selected_preset}, target_zone)
                    advance_simulation_tick(dt_minutes=10)
                    st.session_state.last_action_feedback = tr(f"Applied {preset_labels[selected_preset]} to {target_zone}.", f"Đã bón {preset_labels[selected_preset]} cho {target_zone}.")
                    st.session_state.ctrl_needs_resync = True
                    st.rerun()
            with f_b2:
                if st.button(tr("Spray Bio-Fungicide", "Phun chế phẩm trừ nấm"), width="stretch", help=tr("Cuts leaf fungal disease risk by 78% immediately.", "Giảm ngay 78% nguy cơ bệnh nấm hại lá.")):
                    farm.apply_action("apply_fungicide", {}, target_zone)
                    advance_simulation_tick(dt_minutes=10)
                    st.session_state.last_action_feedback = tr(f"Sprayed Bio-Fungicide on {target_zone}.", f"Đã phun chế phẩm trừ nấm sinh học cho {target_zone}.")
                    st.session_state.ctrl_needs_resync = True
                    st.rerun()

            p_col1, p_col2, p_col3 = st.columns(3)
            with p_col1:
                if st.button(tr("Add Lime ↑ pH", "Bón Vôi ↑ pH"), width="stretch", help=tr("Raises acidic soil pH by adding agricultural limestone.", "Nâng độ pH cho đất bị chua bằng vôi nông nghiệp.")):
                    farm.apply_action("adjust_ph", {"lime_kg": 3.0, "sulfur_kg": 0.0}, target_zone)
                    advance_simulation_tick(dt_minutes=10)
                    st.session_state.last_action_feedback = tr(f"Added Lime to raise soil pH in {target_zone}.", f"Đã bón Vôi nâng pH cho {target_zone}.")
                    st.session_state.ctrl_needs_resync = True
                    st.rerun()
            with p_col2:
                if st.button(tr("Add Sulfur ↓ pH", "Bón Lưu huỳnh ↓ pH"), width="stretch", help=tr("Lowers alkaline soil pH toward the optimal 6.0-6.8 range.", "Hạ độ pH cho đất kiềm về ngưỡng tối ưu 6.0-6.8.")):
                    farm.apply_action("adjust_ph", {"lime_kg": 0.0, "sulfur_kg": 2.5}, target_zone)
                    advance_simulation_tick(dt_minutes=10)
                    st.session_state.last_action_feedback = tr(f"Added Sulfur to lower soil pH in {target_zone}.", f"Đã bón Lưu huỳnh hạ pH cho {target_zone}.")
                    st.session_state.ctrl_needs_resync = True
                    st.rerun()
            with p_col3:
                if st.button(tr("Flush Soil Salt", "Rửa mặn đất"), width="stretch", help=tr("Washes excess dissolved salts out of the root zone.", "Xả nước đẩy lượng muối tích tụ ra khỏi vùng rễ.")):
                    farm.apply_action("flush_salinity", {"liters": 900.0}, target_zone)
                    advance_simulation_tick(dt_minutes=10)
                    st.session_state.last_action_feedback = tr(f"Flushed root-zone salts in {target_zone}.", f"Đã rửa mặn vùng rễ cho {target_zone}.")
                    st.session_state.ctrl_needs_resync = True
                    st.rerun()

    with col_b:
        with st.container(border=True):
            st.markdown(f"<div class='ember-section-title' style='margin-top:0;'>{tr('Covers & Microclimate', 'Che chắn & Điều hòa Vi khí hậu')}</div>", unsafe_allow_html=True)
            shade_val = st.slider(
                tr("Sun Shade Net Coverage %", "Mức kéo lưới che nắng %"),
                min_value=0,
                max_value=90,
                step=5,
                key="w_ctrl_shade",
                help=tr("Reduces intense sunlight, cools leaf temperature, and slows water loss.", "Giảm bức xạ nắng gắt, hạ nhiệt độ tán lá và giảm bốc hơi nước."),
            )
            rain_val = st.slider(
                tr("Retractable Rain Roof %", "Mức đóng mái che mưa %"),
                min_value=0,
                max_value=100,
                step=10,
                key="w_ctrl_rain",
                help=tr("Blocks heavy rain from flooding soil and washing away nutrients.", "Ngăn mưa lớn gây ngập úng vùng rễ và rửa trôi phân bón."),
            )
            fan_val = st.slider(
                tr("Ventilation Fan Speed %", "Tốc độ quạt thông gió %"),
                min_value=0,
                max_value=100,
                step=10,
                key="w_ctrl_fan",
                help=tr("Circulates air to cool the plot and dry wet leaves to stop fungal growth.", "Tăng lưu thông gió giúp hạ nhiệt và làm khô lá để ngừa bệnh nấm."),
            )
            light_val = st.slider(
                tr("Supplemental Grow Light", "Cường độ đèn quang hợp bổ sung"),
                min_value=0,
                max_value=500,
                step=50,
                key="w_ctrl_light",
                help=tr("Provides artificial photosynthetic light during cloudy days or evening hours.", "Bổ sung ánh sáng nhân tạo giúp cây quang hợp khi trời âm u."),
            )

            t_col1, t_col2 = st.columns(2)
            with t_col1:
                mulch_on = st.toggle(tr("Surface Mulch Cover", "Phủ rơm giữ ẩm gốc"), key="w_ctrl_mulch")
                mist_on = st.toggle(tr("Cooling Mist Nozzles", "Béc phun sương làm mát"), key="w_ctrl_mist")
                wind_on = st.toggle(tr("Perimeter Windbreak Net", "Lưới chắn gió quanh vườn"), key="w_ctrl_wind")
            with t_col2:
                heat_on = st.toggle(tr("Frost Protection Heater", "Máy sưởi chống rét"), key="w_ctrl_heat")
                co2_on = st.toggle(tr("CO2 Growth Enrichment", "Bổ sung khí CO2"), key="w_ctrl_co2")
                auto_on = st.toggle(
                    tr("Automatic Smart Control", "Chế độ tự động thông minh"),
                    key="w_ctrl_auto",
                    help=tr("When ON, the farm autopilot automatically adjusts irrigation, shade, fans, and misting during simulation ticks.", "Khi BẬT, hệ thống tự động điều chỉnh tưới, lưới che, quạt và phun sương theo thời tiết."),
                )

            ui["shade"] = int(shade_val)
            ui["rain"] = int(rain_val)
            ui["fan"] = int(fan_val)
            ui["light"] = int(light_val)
            ui["mulch"] = bool(mulch_on)
            ui["mist"] = bool(mist_on)
            ui["wind"] = bool(wind_on)
            ui["heat"] = bool(heat_on)
            ui["co2"] = bool(co2_on)
            ui["auto"] = bool(auto_on)

            if st.button(tr("Save Climate Settings", "Áp dụng cài đặt vi khí hậu"), type="primary", width="stretch"):
                farm.apply_action("set_auto_control", {"enabled": auto_on}, target_zone)
                farm.apply_action("set_shade", {"shade_pct": float(shade_val)}, target_zone)
                farm.apply_action("set_rain_cover", {"rain_cover_pct": float(rain_val)}, target_zone)
                farm.apply_action("set_ventilation", {"fan_pct": float(fan_val)}, target_zone)
                farm.apply_action("set_grow_light", {"grow_light_umol": float(light_val)}, target_zone)
                farm.apply_action("set_mulch", {"active": mulch_on}, target_zone)
                farm.apply_action("set_windbreak", {"active": wind_on}, target_zone)
                farm.apply_action("set_misting", {"active": mist_on}, target_zone)
                farm.apply_action("set_heater", {"active": heat_on, "boost_c": 8.0 if heat_on else 0.0}, target_zone)
                farm.apply_action("set_co2", {"active": co2_on}, target_zone)
                advance_simulation_tick(dt_minutes=10)
                st.session_state.last_action_feedback = tr(f"Saved microclimate & cover settings for {target_zone}.", f"Đã lưu cài đặt vi khí hậu cho {target_zone}.")
                st.session_state.ctrl_needs_resync = True
                st.rerun()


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
            paper_bgcolor="rgb(17, 27, 22)",
            plot_bgcolor="rgb(17, 27, 22)",
            font=dict(color="rgb(158, 181, 169)", size=11),
            xaxis=dict(showgrid=False, automargin=True, nticks=6),
            yaxis=dict(gridcolor="rgb(29, 45, 37)", automargin=True, title="%"),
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
            paper_bgcolor="rgb(17, 27, 22)",
            plot_bgcolor="rgb(17, 27, 22)",
            font=dict(color="rgb(158, 181, 169)", size=11),
            xaxis=dict(showgrid=False, automargin=True, nticks=6),
            yaxis=dict(gridcolor="rgb(29, 45, 37)", automargin=True, title="°C"),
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
        fig3.add_trace(go.Scatter(x=x_time, y=df["avg_nitrogen_mg_kg"], name="Nitrogen", mode="lines", line=dict(color="rgb(20, 184, 166)", width=2.4, shape="spline")))
        fig3.add_trace(go.Scatter(x=x_time, y=df["avg_potassium_mg_kg"], name="Potassium", mode="lines", line=dict(color="rgb(168, 85, 247)", width=2.0, shape="spline")))
        fig3.add_trace(go.Scatter(x=x_time, y=df["avg_phosphorus_mg_kg"], name="Phosphorus", mode="lines", line=dict(color="rgb(16, 185, 129)", width=2.0, shape="spline")))
        fig3.update_layout(
            height=260,
            margin=dict(l=46, r=24, t=38, b=40),
            paper_bgcolor="rgb(17, 27, 22)",
            plot_bgcolor="rgb(17, 27, 22)",
            font=dict(color="rgb(158, 181, 169)", size=11),
            xaxis=dict(showgrid=False, automargin=True, nticks=6),
            yaxis=dict(gridcolor="rgb(29, 45, 37)", automargin=True, title="mg/kg"),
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
            paper_bgcolor="rgb(17, 27, 22)",
            plot_bgcolor="rgb(17, 27, 22)",
            font=dict(color="rgb(158, 181, 169)", size=11),
            xaxis=dict(showgrid=False, automargin=True, nticks=6),
            yaxis=dict(gridcolor="rgb(29, 45, 37)", automargin=True, title="%"),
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
        with st.container(border=True):
            st.markdown(f"<div class='ember-section-title' style='margin-top:0;'>{tr('Day & Night Sampling Intervals', 'Chu kỳ đo theo khung giờ Sáng, Tối và Đêm')}</div>", unsafe_allow_html=True)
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
                save_current_farm_state()
                st.rerun()

        with st.container(border=True):
            st.markdown(f"<div class='ember-section-title' style='margin-top:0;'>{tr('Sensor Reliability & Fault Simulation', 'Giả lập Độ tin cậy & Lỗi Cảm biến')}</div>", unsafe_allow_html=True)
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
                marker_color=["rgb(16, 185, 129)" if 6 <= h < 18 else ("rgb(245, 158, 11)" if 18 <= h < 22 else "rgb(20, 184, 166)") for h in hours_24],
            )
        )
        fig_s.update_layout(
            height=260,
            margin=dict(l=42, r=20, t=22, b=38),
            paper_bgcolor="rgb(17, 27, 22)",
            plot_bgcolor="rgb(17, 27, 22)",
            font=dict(color="rgb(158, 181, 169)", size=11),
            xaxis=dict(showgrid=False, automargin=True, nticks=8, title=tr("Hour of Day", "Giờ trong ngày")),
            yaxis=dict(gridcolor="rgb(29, 45, 37)", automargin=True, title=tr("Readings / Hour", "Số lần đo / Giờ")),
        )
        st.plotly_chart(fig_s, key="plotly_sensor_cadence", width="stretch", config={"displayModeBar": False})
        st.markdown(
            f"<div class='ember-note'><strong>{tr('Cost & Efficiency Summary', 'Tóm tắt Hiệu quả Chi phí')}:</strong> "
            f"{tr('Taking 6 readings per hour during daylight captures every temperature and moisture shift, while slowing to 1-2 readings per hour at night cuts unnecessary sensor activity by nearly 40%.', 'Đo 6 lần mỗi giờ vào ban ngày giúp bắt kịp mọi biến động nắng nóng và độ ẩm, trong khi giảm xuống 1-2 lần mỗi giờ vào ban đêm giúp cắt giảm gần 40% hao phí pin và chi phí vận hành.')}</div>",
            unsafe_allow_html=True,
        )


def render_map_generator_page() -> None:
    farm: Farm = st.session_state.farm
    st.markdown(f"<div class='ember-section-title'>{tr('Easy Farm Map Builder & Visual Plot Customizer', 'Trình Tạo Bản đồ Nông trại & Tùy chỉnh Trực quan')}</div>", unsafe_allow_html=True)

    fb = st.session_state.get("last_action_feedback", "")
    if fb:
        st.markdown(f"<div class='ember-feedback'>{fb}</div>", unsafe_allow_html=True)

    col1, col2 = st.columns(2)
    with col1:
        with st.container(border=True):
            st.markdown(f"<div class='ember-section-title' style='margin-top:0;'>{tr('1. Ready-Made Farm Layouts', '1. Chọn Bản đồ Mẫu Tích hợp Sẵn')}</div>", unsafe_allow_html=True)
            preset_maps = {
                "default_farm_map.csv": tr("Standard 9-Plot Mixed Farm — 3x3 Balanced Grid", "Nông trại Đa canh 9 Phân khu Chuẩn — Lưới 3x3"),
                "highland_terraced_farm.csv": tr("Terraced Hillside Farm — 3x3 Sloped Elevation", "Nông trại Bậc thang Đồi dốc — Lưới 3x3 có Cao độ"),
                "greenhouse_hydro_farm.csv": tr("High-Tech Hydroponic Greenhouse — 2x4 Protected Grid", "Nhà kính Thủy canh Công nghệ cao — Lưới 2x4"),
            }
            preset_desc = {
                "default_farm_map.csv": tr("Balanced outdoor farm with coffee, tomato, bell pepper, strawberry, lettuce, cucumber, melon, herbs, and rice paddy.", "Nông trại ngoài trời đa dạng 9 loại cây trồng với các thông số đất và dinh dưỡng cân bằng."),
                "highland_terraced_farm.csv": tr("Steep highland terraces where rainwater naturally runs downhill from upper plots to lower plots.", "Địa hình đồi núi bậc thang với độ dốc cao, nước mưa chảy tràn tự nhiên từ ô cao xuống ô thấp."),
                "greenhouse_hydro_farm.csv": tr("Enclosed smart greenhouse with high rain-roof protection and precise mist/drip irrigation.", "Nhà kính khép kín có mái che mưa toàn phần, tối ưu tưới nhỏ giọt và phun sương."),
            }
            chosen_preset = st.selectbox(tr("Built-in Farm Layouts", "Bản đồ mẫu tích hợp sẵn"), options=list(preset_maps.keys()), format_func=lambda k: preset_maps[k])
            st.markdown(f"<div style='font-size:12.5px; color:rgb(158,181,169); margin-bottom:10px;'>{preset_desc[chosen_preset]}</div>", unsafe_allow_html=True)
            if st.button(tr("Load Selected Layout", "Nạp bản đồ mẫu đã chọn"), type="primary", width="stretch"):
                p_path = ROOT_DIR / "config" / "maps" / chosen_preset
                specs = load_map_from_csv(p_path)
                reload_farm_with_specs(specs)
                st.session_state.last_action_feedback = tr(f"Loaded layout: {preset_maps[chosen_preset]}", f"Đã nạp bản đồ: {preset_maps[chosen_preset]}")
                st.rerun()

            st.markdown(f"<div style='border-top:1px solid rgb(35,54,44); margin:12px 0 8px 0; padding-top:8px; font-size:12.5px; font-weight:600; color:rgb(158,181,169);'>{tr('Or Import Custom .CSV File', 'Hoặc Nạp Tệp .CSV Riêng')}</div>", unsafe_allow_html=True)
            uploaded = st.file_uploader(tr("Upload .csv map file", "Tải tệp bản đồ .csv"), type=["csv"], label_visibility="collapsed")
            if uploaded is not None:
                raw_text = uploaded.getvalue().decode("utf-8")
                parsed_specs, errors = parse_map_csv_text(raw_text)
                if errors:
                    for e in errors:
                        st.error(e)
                elif st.button(tr("Apply Uploaded CSV Map", "Áp dụng tệp CSV vừa tải lên"), width="stretch"):
                    reload_farm_with_specs(parsed_specs)
                    st.session_state.last_action_feedback = tr("Loaded custom CSV farm layout.", "Đã nạp bản đồ nông trại từ tệp CSV.")
                    st.rerun()

    with col2:
        with st.container(border=True):
            st.markdown(f"<div class='ember-section-title' style='margin-top:0;'>{tr('2. Easy Grid Builder', '2. Tạo Nhanh Bản đồ Lưới Mới')}</div>", unsafe_allow_html=True)
            g_col1, g_col2 = st.columns(2)
            with g_col1:
                n_rows = st.number_input(tr("Number of Rows", "Số hàng ngang"), min_value=1, max_value=6, value=2)
                base_area = st.number_input(tr("Plot Area in m²", "Diện tích mỗi ô m²"), min_value=50.0, max_value=2000.0, value=250.0, step=50.0)
            with g_col2:
                n_cols = st.number_input(tr("Number of Columns", "Số cột dọc"), min_value=1, max_value=6, value=3)
                terrain_style = st.selectbox(
                    tr("Terrain Style", "Kiểu địa hình"),
                    options=["flat", "gentle", "terraced"],
                    format_func=lambda t: {
                        "flat": tr("Flat Farmland — 0.5° slope", "Đồng bằng bằng phẳng — dốc 0.5°"),
                        "gentle": tr("Gentle Hillside — 3.5° slope", "Đồi thoai thoải — dốc 3.5°"),
                        "terraced": tr("Terraced Mountain — 9.0° slope", "Ruộng bậc thang — dốc 9.0°"),
                    }[t],
                )
            start_cond = st.selectbox(
                tr("Starting Condition", "Trạng thái khởi đầu"),
                options=["optimal", "dry", "low_n"],
                format_func=lambda c: {
                    "optimal": tr("Optimal Healthy — Balanced moisture & nutrients", "Tối ưu Khỏe mạnh — Ẩm độ & dinh dưỡng cân bằng"),
                    "dry": tr("Dry Drought Challenge — Low starting moisture ~16%", "Thử thách Khô hạn — Độ ẩm ban đầu thấp ~16%"),
                    "low_n": tr("Low Nutrient Challenge — Low nitrogen ~65 mg/kg", "Thử thách Thiếu Đạm — Hàm lượng đạm thấp ~65 mg/kg"),
                }[c],
            )
            if st.button(tr("Generate New Grid Map", "Khởi tạo Bản đồ Lưới mới"), type="primary", width="stretch"):
                slope_map = {"flat": 0.5, "gentle": 3.5, "terraced": 9.0}
                elev_step_map = {"flat": 0.2, "gentle": 1.2, "terraced": 3.0}
                new_specs = generate_custom_grid_map(
                    rows=int(n_rows),
                    cols=int(n_cols),
                    default_crop="Diverse",
                    default_soil="diverse",
                    top_elevation_m=15.0,
                    elevation_drop_per_row=elev_step_map[terrain_style],
                    area_m2=float(base_area),
                    slope_deg=slope_map[terrain_style],
                )
                for sp in new_specs:
                    sp.elevation_m = round(15.0 - sp.row * elev_step_map[terrain_style] - sp.col * 0.3, 1)
                    if start_cond == "optimal":
                        sp.initial_moisture_pct = 32.0
                        sp.initial_n_mg_kg = 108.0
                    elif start_cond == "dry":
                        sp.initial_moisture_pct = 16.0
                        sp.initial_n_mg_kg = 104.0
                    elif start_cond == "low_n":
                        sp.initial_moisture_pct = 31.0
                        sp.initial_n_mg_kg = 65.0
                reload_farm_with_specs(new_specs)
                st.session_state.last_action_feedback = tr(f"Generated {int(n_rows)}x{int(n_cols)} grid map · {terrain_style} · {start_cond}.", f"Đã tạo bản đồ lưới {int(n_rows)}x{int(n_cols)} mới.")
                st.rerun()

    with st.container(border=True):
        st.markdown(f"<div class='ember-section-title' style='margin-top:0;'>{tr('3. Visual Plot Customizer & Live 2D Preview', '3. Tùy chỉnh Từng Phân khu & Xem trước Bản đồ 2D')}</div>", unsafe_allow_html=True)
        zones_flat = [z.flat_summary() for z in farm.zones.values()]
        max_r = max(z["row"] for z in zones_flat) + 1
        max_c = max(z["col"] for z in zones_flat) + 1
        z_mat = np.full((max_r, max_c), np.nan)
        text_mat = [["" for _ in range(max_c)] for _ in range(max_r)]
        for zf in zones_flat:
            r, c = zf["row"], zf["col"]
            z_mat[r, c] = float(zf["soil_moisture_pct"])
            text_mat[r][c] = f"<b>{zf['zone_id']}</b><br>{zf['crop_type']}<br>{zf['soil_type']} · {zf['soil_moisture_pct']:.0f}%"

        pv_col, ed_col = st.columns([1.15, 1.0])
        with pv_col:
            fig_pv = go.Figure(
                data=go.Heatmap(
                    z=z_mat,
                    text=text_mat,
                    texttemplate="%{text}",
                    textfont={"size": 12, "color": "rgb(240, 247, 244)"},
                    colorscale=DARK_MAP_POS_SCALE,
                    showscale=False,
                    xgap=6,
                    ygap=6,
                    hoverinfo="text",
                )
            )
            fig_pv.update_layout(
                height=310,
                margin=dict(l=16, r=16, t=12, b=16),
                paper_bgcolor="rgb(17, 27, 22)",
                plot_bgcolor="rgb(17, 27, 22)",
                font=dict(color="rgb(240, 247, 244)", family="Inter, sans-serif", size=12),
                xaxis=dict(tickvals=list(range(max_c)), ticktext=[f"{tr('Col', 'Cột')} {c + 1}" for c in range(max_c)], showgrid=False),
                yaxis=dict(tickvals=list(range(max_r)), ticktext=[f"{tr('Row', 'Hàng')} {r + 1}" for r in range(max_r)], autorange="reversed", showgrid=False),
            )
            st.plotly_chart(fig_pv, key="plotly_map_gen_preview", width="stretch", config={"displayModeBar": False})

        with ed_col:
            zone_ids = list(farm.zones.keys())
            sel_zid = st.selectbox(
                tr("Select Plot to Customize", "Chọn ô đất muốn chỉnh sửa"),
                options=zone_ids,
                format_func=lambda zid: f"{zid} — {farm.zones[zid].zone_name} · {farm.zones[zid].crop.crop_type}",
            )
            sel_z = farm.zones[sel_zid]
            new_zname = st.text_input(tr("Plot Name", "Tên phân khu"), value=sel_z.zone_name)
            ep1, ep2 = st.columns(2)
            crop_opts = list(CROP_PROFILES.keys())
            soil_opts = list(SOIL_HYDRAULIC_TABLE.keys())
            irr_opts = list(IRRIGATION_EFFICIENCY.keys())
            with ep1:
                new_crop = st.selectbox(tr("Crop Type", "Loại cây trồng"), options=crop_opts, index=crop_opts.index(sel_z.crop.crop_type) if sel_z.crop.crop_type in crop_opts else 0)
                new_irr = st.selectbox(tr("Irrigation Method", "Kiểu tưới"), options=irr_opts, index=irr_opts.index(sel_z.actuators.irrigation_method) if sel_z.actuators.irrigation_method in irr_opts else 0)
            with ep2:
                new_soil = st.selectbox(tr("Soil Type", "Loại đất"), options=soil_opts, index=soil_opts.index(sel_z.soil.soil_type) if sel_z.soil.soil_type in soil_opts else 0)
                new_elev = st.number_input(tr("Elevation in m", "Cao độ tính bằng m"), min_value=0.0, max_value=2500.0, value=float(sel_z.elevation_m), step=0.5)
            cond_preset = st.selectbox(
                tr("Starting Condition Preset", "Mẫu trạng thái phân khu"),
                options=["keep", "optimal", "dry", "wet", "low_n", "acidic"],
                format_func=lambda p: {
                    "keep": tr("Keep Current Readings", "Giữ nguyên thông số hiện tại"),
                    "optimal": tr("Optimal Healthy — 32% moisture · 110 N · pH 6.4", "Tối ưu Khỏe mạnh — Ẩm 32% · Đạm 110 · pH 6.4"),
                    "dry": tr("Dry Soil — 15% moisture", "Đất khô hạn — Ẩm 15%"),
                    "wet": tr("Waterlogged — 52% moisture", "Đất ngập úng — Ẩm 52%"),
                    "low_n": tr("Low Nitrogen — 62 mg/kg", "Thiếu đạm — 62 mg/kg"),
                    "acidic": tr("Acidic Soil — pH 5.0", "Đất chua — pH 5.0"),
                }[p],
            )
            if st.button(tr("Update Selected Plot", "Cập nhật Phân khu đã chọn"), type="primary", width="stretch"):
                sel_z.zone_name = new_zname.strip() or sel_z.zone_name
                sel_z.crop.crop_type = new_crop
                sel_z.soil.soil_type = new_soil
                sel_z.actuators.irrigation_method = new_irr
                sel_z.elevation_m = float(new_elev)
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
                advance_simulation_tick(dt_minutes=10)
                st.session_state.last_action_feedback = tr(f"Updated plot {sel_zid} — {sel_z.zone_name}.", f"Đã cập nhật phân khu {sel_zid} — {sel_z.zone_name}.")
                st.session_state.ctrl_needs_resync = True
                st.rerun()

    with st.container(border=True):
        st.markdown(f"<div class='ember-section-title' style='margin-top:0;'>{tr('4. Current Farm Layout Summary & Export', '4. Bảng Tóm tắt Bản đồ & Xuất tệp CSV')}</div>", unsafe_allow_html=True)
        summary_rows = ""
        for z in farm.zones.values():
            summary_rows += (
                f"<tr>"
                f"<td><strong>{z.zone_id}</strong> — {z.zone_name}</td>"
                f"<td>R{z.row + 1} · C{z.col + 1}</td>"
                f"<td>{z.crop.crop_type}</td>"
                f"<td>{z.soil.soil_type}</td>"
                f"<td>{z.area_m2:.0f} m² · {z.elevation_m:.1f} m</td>"
                f"<td>{z.actuators.irrigation_method}</td>"
                f"</tr>"
            )
        st.markdown(
            f"<div style='overflow-x:auto; margin-bottom:10px;'>"
            f"<table class='ember-table'>"
            f"<thead><tr>"
            f"<th>{tr('Plot', 'Phân khu')}</th>"
            f"<th>{tr('Grid', 'Vị trí')}</th>"
            f"<th>{tr('Crop', 'Cây trồng')}</th>"
            f"<th>{tr('Soil', 'Loại đất')}</th>"
            f"<th>{tr('Area & Elevation', 'Diện tích & Cao độ')}</th>"
            f"<th>{tr('Irrigation', 'Kiểu tưới')}</th>"
            f"</tr></thead><tbody>{summary_rows}</tbody></table></div>",
            unsafe_allow_html=True,
        )

        current_specs = farm.export_current_map_Specs()
        df_specs = pd.DataFrame([s.to_dict() for s in current_specs])
        csv_download = df_specs.to_csv(index=False)
        st.download_button(
            label=tr("Download Farm Map .CSV", "Tải bản đồ .CSV về máy"),
            data=csv_download,
            file_name="custom_farm_map.csv",
            mime="text/csv",
            width="stretch",
        )

        with st.expander(tr("Advanced: Raw CSV Table Editor", "Nâng cao: Chỉnh sửa Bảng CSV Chi tiết")):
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
            if st.button(tr("Apply Edited Table to Live Farm", "Áp dụng bảng đã chỉnh sửa vào Nông trại"), width="stretch"):
                csv_buf = edited_df.to_csv(index=False)
                parsed_specs, errs = parse_map_csv_text(csv_buf)
                if not errs and parsed_specs:
                    reload_farm_with_specs(parsed_specs)
                    st.rerun()


def render_sidebar() -> str:
    farm: Farm = st.session_state.farm
    with st.sidebar:
        st.markdown(
            f"<div style='display:flex; align-items:center; gap:10px; padding:4px 0 14px 0; border-bottom:1px solid rgb(35,54,44); margin-bottom:12px;'>"
            f"{BRAND_SVG}<span style='font-size:17px; font-weight:700; color:rgb(240,247,244);'>Virtual Farm Lab</span>"
            f"</div>",
            unsafe_allow_html=True,
        )

        st.markdown(f"<div style='font-size:11.5px; font-weight:600; color:rgb(107,130,118); text-transform:uppercase; letter-spacing:0.5px; margin-bottom:6px;'>{tr('Navigation', 'Điều hướng')}</div>", unsafe_allow_html=True)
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

        st.markdown(f"<div style='border-top:1px solid rgb(35,54,44); margin:14px 0 10px 0; padding-top:12px; font-size:11.5px; font-weight:600; color:rgb(107,130,118); text-transform:uppercase; letter-spacing:0.5px;'>{tr('Weather Environment', 'Kịch bản Thời tiết')}</div>", unsafe_allow_html=True)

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
            if chosen_scen == "drought":
                for z in farm.zones.values():
                    z.soil.moisture_pct = round(max(13.5, z.soil.moisture_pct - 12.0), 2)
            for _ in range(6):
                advance_simulation_tick(dt_minutes=10, persist=False)
            st.session_state.ctrl_needs_resync = True
            st.session_state.last_action_feedback = ""
            save_current_farm_state()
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

        st.markdown(f"<div style='border-top:1px solid rgb(35,54,44); margin:12px 0 10px 0; padding-top:12px; font-size:11.5px; font-weight:600; color:rgb(107,130,118); text-transform:uppercase; letter-spacing:0.5px;'>{tr('Simulation Stepping', 'Tiến trình Mô phỏng')}</div>", unsafe_allow_html=True)

        s_col1, s_col2 = st.columns(2)
        with s_col1:
            if st.button(tr("+10 Min", "+10 Phút"), width="stretch", help=tr("Advance simulation by 10 minutes.", "Tiến thời gian mô phỏng thêm 10 phút.")):
                advance_simulation_tick(dt_minutes=10)
            if st.button(tr("+6 Hours", "+6 Giờ"), width="stretch", help=tr("Fast-forward 6 hours.", "Tua nhanh 6 giờ liên tiếp.")):
                for _ in range(36):
                    advance_simulation_tick(dt_minutes=10, persist=False)
                save_current_farm_state()
        with s_col2:
            if st.button(tr("+1 Hour", "+1 Giờ"), width="stretch", help=tr("Advance simulation by 1 hour.", "Tiến thời gian mô phỏng thêm 1 giờ.")):
                for _ in range(6):
                    advance_simulation_tick(dt_minutes=10, persist=False)
                save_current_farm_state()
            if st.button(tr("+1 Day", "+1 Ngày"), width="stretch", help=tr("Simulate a full 24-hour cycle.", "Mô phỏng trọn vẹn 1 ngày đêm 24 giờ.")):
                for _ in range(144):
                    advance_simulation_tick(dt_minutes=10, persist=False)
                save_current_farm_state()

        auto_val = st.toggle(
            tr("Auto-Run Simulation", "Tự động chạy liên tục"),
            value=st.session_state.auto_run,
            help=tr("Continuously advances simulation time without page flicker.", "Tự động chạy mô phỏng liên tục mượt mà không nháy trang."),
        )
        st.session_state.auto_run = auto_val
        if auto_val:
            st.markdown(f"<div style='padding:2px 0 8px 2px;'><span class='running-shimmer'>{tr('Running', 'Đang chạy')}</span></div>", unsafe_allow_html=True)

        st.markdown(f"<div style='border-top:1px solid rgb(35,54,44); margin:10px 0 8px 0; padding-top:10px; font-size:11.5px; font-weight:600; color:rgb(107,130,118); text-transform:uppercase; letter-spacing:0.5px;'>{tr('Quick Actions', 'Thao tác Nhanh')}</div>", unsafe_allow_html=True)
        q_col1, q_col2 = st.columns(2)
        with q_col1:
            if st.button(tr("Water All", "Tưới toàn bộ"), width="stretch", help=tr("Apply drip irrigation scaled to every plot immediately.", "Tưới nhỏ giọt ngay theo diện tích cho từng phân khu.")):
                tot_l = apply_scaled_watering("ALL", 9.0, "drip")
                advance_simulation_tick(dt_minutes=10, persist=False)
                _ensure_dry_soil_cleared("ALL")
                st.session_state.ctrl_needs_resync = True
                st.session_state.last_action_feedback = tr(f"Applied {tot_l:.0f} L drip irrigation across all plots.", f"Đã tưới nhỏ giọt {tot_l:.0f} Lít cho toàn bộ phân khu.")
                save_current_farm_state()
            if st.button(tr("Shade 60%", "Che nắng 60%"), width="stretch", help=tr("Deploy overhead shade nets to 60% across all plots to cool leaves.", "Kéo lưới che nắng mức 60% cho toàn bộ phân khu để hạ nhiệt lá.")):
                farm.apply_action("set_shade", {"shade_pct": 60.0}, "ALL")
                advance_simulation_tick(dt_minutes=10)
                st.session_state.ctrl_needs_resync = True
                st.session_state.last_action_feedback = tr("Deployed 60% shade net across all plots.", "Đã kéo lưới che nắng 60% cho toàn bộ phân khu.")
        with q_col2:
            if st.button(tr("Feed NPK", "Bón phân NPK"), width="stretch", help=tr("Apply balanced 20-20-20 NPK nutrients to all plots.", "Bón phân NPK cân bằng 20-20-20 cho toàn nông trại.")):
                farm.apply_action("fertilize", {"preset": "balanced_npk_20_20_20"}, "ALL")
                advance_simulation_tick(dt_minutes=10)
                st.session_state.ctrl_needs_resync = True
                st.session_state.last_action_feedback = tr("Applied Balanced NPK 20-20-20 to all plots.", "Đã bón phân NPK cân bằng 20-20-20 cho toàn nông trại.")
            if st.button(tr("Reset Farm", "Đặt lại"), width="stretch", help=tr("Reset the farm simulation back to its clean initial baseline.", "Khôi phục nông trại về trạng thái khởi đầu tiêu chuẩn.")):
                repo_obj: Repository | None = st.session_state.get("repo")
                if repo_obj is not None:
                    repo_obj.delete_farm_state(DEFAULT_FARM_ID)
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


if __name__ == "__main__":
    main()
